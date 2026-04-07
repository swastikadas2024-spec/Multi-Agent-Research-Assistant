import json
import os
import secrets
import time
from typing import Optional
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.orm import Session
import httpx
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token

from auth import (
    create_access_token,
    create_refresh_token,
    generate_verification_code,
    hash_password,
    verify_password,
    verify_token,
)
from database import User, get_db
from search import ResearchAgentError, run_research, run_research_stepwise
from sms_service import sms_service


app = FastAPI(title="Research Agent API")

CACHE_TTL_SECONDS = 600
response_cache: dict[tuple[str, int], tuple["ResearchResponse", float]] = {}

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
BACKEND_BASE_URL = os.getenv("BACKEND_BASE_URL", "http://127.0.0.1:8000")
FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", "http://localhost:3000")
CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "")

allowed_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
if FRONTEND_BASE_URL and FRONTEND_BASE_URL not in allowed_origins:
    allowed_origins.append(FRONTEND_BASE_URL)

if CORS_ALLOWED_ORIGINS:
    for origin in [value.strip() for value in CORS_ALLOWED_ORIGINS.split(",") if value.strip()]:
        if origin not in allowed_origins:
            allowed_origins.append(origin)

google_oauth_states: dict[str, float] = {}
google_login_codes: dict[str, tuple[dict[str, object], float]] = {}
GOOGLE_STATE_TTL_SECONDS = 600
GOOGLE_CODE_TTL_SECONDS = 120

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start) * 1000
    print(f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms:.1f} ms)")
    return response


class ResearchRequest(BaseModel):
    topic: str
    max_results: int = Field(default=5, ge=1, le=10)


class ResearchResponse(BaseModel):
    topic: str
    report: str
    citations: list[str]


class CacheStatsResponse(BaseModel):
    entries: int
    ttl_seconds: int
    oldest_age_seconds: float
    newest_age_seconds: float


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    phone: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: dict[str, object]


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    phone: Optional[str] = None
    is_phone_verified: bool
    is_email_verified: bool
    is_active: bool


class PhoneVerificationRequest(BaseModel):
    phone: str


class VerifyPhoneCodeRequest(BaseModel):
    code: str


class GoogleCodeExchangeRequest(BaseModel):
    code: str


def get_token_from_header(request: Request) -> str:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    scheme, separator, token = auth_header.strip().partition(" ")
    if separator != " " or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    return token.strip()


def get_current_user(
    token: str = Depends(get_token_from_header),
    db: Session = Depends(get_db),
) -> User:
    payload = verify_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )

    user_id_raw = payload.get("sub")
    try:
        user_id = int(user_id_raw)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        ) from None

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    return user


def sse_event(event_name: str, payload: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


def prune_google_oauth_states() -> None:
    now = time.time()
    expired = [key for key, created_at in google_oauth_states.items() if now - created_at > GOOGLE_STATE_TTL_SECONDS]
    for key in expired:
        google_oauth_states.pop(key, None)


def prune_google_login_codes() -> None:
    now = time.time()
    expired = [key for key, (_, created_at) in google_login_codes.items() if now - created_at > GOOGLE_CODE_TTL_SECONDS]
    for key in expired:
        google_login_codes.pop(key, None)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/auth/google/status")
def google_status() -> dict[str, bool]:
    configured = bool(
        GOOGLE_CLIENT_ID
        and GOOGLE_CLIENT_SECRET
        and GOOGLE_CLIENT_ID != "your-google-client-id-here"
        and GOOGLE_CLIENT_SECRET != "your-google-client-secret-here"
    )
    return {"configured": configured}


@app.post("/auth/register", response_model=TokenResponse)
def register(request: RegisterRequest, db: Session = Depends(get_db)):
    existing_user = db.query(User).filter(User.email == request.email).first()
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")

    if request.phone:
        existing_phone = db.query(User).filter(User.phone == request.phone).first()
        if existing_phone:
            raise HTTPException(status_code=400, detail="Phone number already registered")

    user = User(
        email=request.email,
        phone=request.phone,
        password_hash=hash_password(request.password),
        is_email_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    if request.phone:
        verification_code = generate_verification_code()
        user.phone_verification_code = verification_code
        db.commit()
        sms_service.send_verification_code(request.phone, verification_code)

    access_token = create_access_token(data={"sub": str(user.id)})
    refresh_token = create_refresh_token(data={"sub": str(user.id)})

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user={
            "id": user.id,
            "email": user.email,
            "phone": user.phone,
            "is_phone_verified": user.is_phone_verified,
        },
    )


@app.post("/auth/login", response_model=TokenResponse)
def login(request: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == request.email).first()
    if not user or not verify_password(request.password, user.password_hash or ""):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is inactive")

    access_token = create_access_token(data={"sub": str(user.id)})
    refresh_token = create_refresh_token(data={"sub": str(user.id)})

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user={
            "id": user.id,
            "email": user.email,
            "phone": user.phone,
            "is_phone_verified": user.is_phone_verified,
        },
    )


@app.post("/auth/logout")
def logout(current_user: User = Depends(get_current_user)):
    return {"message": "Logged out successfully"}


@app.post("/auth/request-phone-verification")
def request_phone_verification(
    request: PhoneVerificationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.query(User).filter(
        User.phone == request.phone,
        User.id != current_user.id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Phone number already registered")

    verification_code = generate_verification_code()
    current_user.phone = request.phone
    current_user.phone_verification_code = verification_code
    db.commit()

    success = sms_service.send_verification_code(request.phone, verification_code)
    if not success and not sms_service.is_demo_mode():
        raise HTTPException(status_code=500, detail="Failed to send SMS")

    return {"message": "Verification code sent", "demo_mode": sms_service.is_demo_mode()}


@app.post("/auth/verify-phone")
def verify_phone(
    request: VerifyPhoneCodeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if request.code != current_user.phone_verification_code:
        raise HTTPException(status_code=400, detail="Invalid verification code")

    current_user.is_phone_verified = True
    current_user.phone_verification_code = None
    db.commit()

    return {"message": "Phone verified successfully"}


@app.get("/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@app.post("/auth/refresh", response_model=TokenResponse)
def refresh_token(current_user: User = Depends(get_current_user)):
    access_token = create_access_token(data={"sub": str(current_user.id)})
    refresh_token_value = create_refresh_token(data={"sub": str(current_user.id)})

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token_value,
        user={
            "id": current_user.id,
            "email": current_user.email,
            "phone": current_user.phone,
            "is_phone_verified": current_user.is_phone_verified,
        },
    )


@app.get("/auth/google/login")
def google_login():
    """Start Google OAuth authorization flow."""
    if not GOOGLE_CLIENT_ID or GOOGLE_CLIENT_ID == "your-google-client-id-here":
        raise HTTPException(
            status_code=500,
            detail="Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.",
        )

    prune_google_oauth_states()
    state = secrets.token_urlsafe(32)
    google_oauth_states[state] = time.time()

    redirect_uri = f"{BACKEND_BASE_URL}/auth/google/callback"
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    }

    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    return RedirectResponse(url=auth_url)


@app.get("/auth/google/callback")
def google_callback(code: str, state: str, db: Session = Depends(get_db)):
    """Handle Google OAuth callback and issue one-time exchange code for frontend."""
    prune_google_oauth_states()

    state_created_at = google_oauth_states.pop(state, None)
    if state_created_at is None:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")

    if time.time() - state_created_at > GOOGLE_STATE_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="Expired OAuth state")

    redirect_uri = f"{BACKEND_BASE_URL}/auth/google/callback"

    token_response = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=20,
    )

    if token_response.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to exchange Google auth code")

    token_data = token_response.json()
    raw_id_token = token_data.get("id_token")
    if not raw_id_token:
        raise HTTPException(status_code=502, detail="Google did not return ID token")

    try:
        google_payload = id_token.verify_oauth2_token(
            raw_id_token,
            GoogleRequest(),
            GOOGLE_CLIENT_ID,
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid Google token: {exc}") from exc

    google_sub = str(google_payload.get("sub", "")).strip()
    email = str(google_payload.get("email", "")).strip().lower()
    email_verified = bool(google_payload.get("email_verified", False))

    if not google_sub or not email:
        raise HTTPException(status_code=400, detail="Google account missing required fields")

    user = db.query(User).filter(User.google_id == google_sub).first()
    if user is None:
        user = db.query(User).filter(User.email == email).first()

    if user is None:
        user = User(
            email=email,
            google_id=google_sub,
            is_email_verified=email_verified,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        updated = False
        if not user.google_id:
            user.google_id = google_sub
            updated = True
        if email_verified and not user.is_email_verified:
            user.is_email_verified = True
            updated = True
        if updated:
            db.commit()
            db.refresh(user)

    access_token = create_access_token(data={"sub": str(user.id)})
    refresh_token_value = create_refresh_token(data={"sub": str(user.id)})

    prune_google_login_codes()
    one_time_code = secrets.token_urlsafe(32)
    google_login_codes[one_time_code] = (
        {
            "access_token": access_token,
            "refresh_token": refresh_token_value,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "email": user.email,
                "phone": user.phone,
                "is_phone_verified": user.is_phone_verified,
            },
        },
        time.time(),
    )

    return RedirectResponse(url=f"{FRONTEND_BASE_URL}/auth/callback?code={one_time_code}")


@app.post("/auth/google/exchange", response_model=TokenResponse)
def exchange_google_code(request: GoogleCodeExchangeRequest):
    """Exchange one-time frontend code for auth tokens after Google callback."""
    prune_google_login_codes()
    stored = google_login_codes.pop(request.code, None)
    if stored is None:
        raise HTTPException(status_code=400, detail="Invalid or expired Google login code")

    token_bundle, _created_at = stored
    return TokenResponse(**token_bundle)


@app.post("/research", response_model=ResearchResponse)
def research(
    request: ResearchRequest,
    current_user: User = Depends(get_current_user),
) -> ResearchResponse:
    topic = request.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Topic must not be empty.")

    cache_key = (topic.lower(), request.max_results)
    cached_entry = response_cache.get(cache_key)
    if cached_entry is not None:
        cached_response, cached_at = cached_entry
        age_seconds = time.time() - cached_at
        if age_seconds <= CACHE_TTL_SECONDS:
            print(f"Cache hit for topic='{topic}' max_results={request.max_results}")
            return cached_response

        response_cache.pop(cache_key, None)

    try:
        result = run_research(topic, max_results=request.max_results)
        response = ResearchResponse(
            topic=result["topic"],
            report=result["report"],
            citations=result["citations"],
        )
        response_cache[cache_key] = (response, time.time())
        return response
    except ResearchAgentError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected server error: {exc}") from exc


@app.get("/research/stream")
def research_stream(
    topic: str,
    max_results: int = Query(default=5, ge=1, le=10),
    current_user: User = Depends(get_current_user),
):
    normalized_topic = topic.strip()
    if not normalized_topic:
        raise HTTPException(status_code=400, detail="Topic must not be empty.")

    def event_generator():
        cache_key = (normalized_topic.lower(), max_results)
        cached_entry = response_cache.get(cache_key)
        if cached_entry is not None:
            cached_response, cached_at = cached_entry
            age_seconds = time.time() - cached_at
            if age_seconds <= CACHE_TTL_SECONDS:
                yield sse_event(
                    "cache_hit",
                    {
                        "topic": normalized_topic,
                        "max_results": max_results,
                    },
                )
                yield sse_event("completed", cached_response.model_dump())
                return
            response_cache.pop(cache_key, None)

        yield sse_event(
            "start",
            {
                "topic": normalized_topic,
                "max_results": max_results,
            },
        )

        try:
            for update in run_research_stepwise(normalized_topic, max_results=max_results):
                stage = update.get("stage")
                if stage == "completed":
                    result = update["result"]
                    response = ResearchResponse(
                        topic=result["topic"],
                        report=result["report"],
                        citations=result["citations"],
                    )
                    response_cache[cache_key] = (response, time.time())
                    yield sse_event("completed", response.model_dump())
                else:
                    yield sse_event("progress", update)
        except ResearchAgentError as exc:
            yield sse_event("error", {"detail": str(exc)})
        except Exception as exc:
            yield sse_event("error", {"detail": f"Unexpected server error: {exc}"})

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/cache/clear")
def clear_cache() -> dict[str, int]:
    cleared = len(response_cache)
    response_cache.clear()
    return {"cleared_entries": cleared}


def prune_expired_cache_entries() -> None:
    now = time.time()
    expired_keys: list[tuple[str, int]] = []

    for key, (_, cached_at) in response_cache.items():
        if now - cached_at > CACHE_TTL_SECONDS:
            expired_keys.append(key)

    for key in expired_keys:
        response_cache.pop(key, None)


@app.get("/cache/stats", response_model=CacheStatsResponse)
def cache_stats() -> CacheStatsResponse:
    prune_expired_cache_entries()

    if not response_cache:
        return CacheStatsResponse(
            entries=0,
            ttl_seconds=CACHE_TTL_SECONDS,
            oldest_age_seconds=0.0,
            newest_age_seconds=0.0,
        )

    now = time.time()
    ages = [now - cached_at for (_, cached_at) in response_cache.values()]
    return CacheStatsResponse(
        entries=len(response_cache),
        ttl_seconds=CACHE_TTL_SECONDS,
        oldest_age_seconds=max(ages),
        newest_age_seconds=min(ages),
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
