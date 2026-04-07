import httpx
import json

client = httpx.Client(timeout=10)
try:
    response = client.post('http://127.0.0.1:8000/auth/register', json={
        'email': 'testuser@example.com',
        'password': 'SecurePassword123'
    })
    print("Status:", response.status_code)
    if response.status_code == 200:
        data = response.json()
        print("Success! User registered")
        print("Token type:", data.get("token_type"))
        print("User email:", data.get("user", {}).get("email"))
    else:
        print("Error Response:", response.text)
except Exception as e:
    print("Exception:", str(e))
