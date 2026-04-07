import httpx
import json

client = httpx.Client(timeout=10)

# Test 1: Register a new user
print("=== TEST 1: User Registration ===")
register_response = client.post('http://127.0.0.1:8000/auth/register', json={
    'email': 'demo@research-agent.ai',
    'password': 'DemoPassword789'
})
print(f"Status: {register_response.status_code}")
if register_response.status_code == 200:
    reg_data = register_response.json()
    access_token = reg_data.get('access_token')
    user_info = reg_data.get('user', {})
    print(f"Success! Registered: {user_info.get('email')}")
    print(f"Token type: {reg_data.get('token_type')}")
    
    # Test 2: Try to access protected research endpoint with token
    print("\n=== TEST 2: Protected Research Endpoint ===")
    research_response = client.get(
        'http://127.0.0.1:8000/auth/me',
        headers={'Authorization': f'Bearer {access_token}'}
    )
    print(f"Status: {research_response.status_code}")
    if research_response.status_code == 200:
        user_data = research_response.json()
        print(f"User fetched: {user_data.get('email')}")
        print(f"Email verified: {user_data.get('is_email_verified')}")
        
        # Test 3: Try to run research without auth (should fail)
        print("\n=== TEST 3: Research Without Auth (should fail) ===")
        no_auth_response = client.post('http://127.0.0.1:8000/research', json={
            'topic': 'test topic',
            'max_results': 3
        })
        print(f"Status: {no_auth_response.status_code} (expected 401)")
        
        # Test 4: Try to run research with auth (should work)
        print("\n=== TEST 4: Research With Auth (should work) ===")
        auth_response = client.post(
            'http://127.0.0.1:8000/research',
            json={'topic': 'AI trends', 'max_results': 1},
            headers={'Authorization': f'Bearer {access_token}'}
        )
        print(f"Status: {auth_response.status_code}")
        if auth_response.status_code == 200:
            print("SUCCESS! Auth-protected research endpoint works!")
        else:
            print(f"Error: {auth_response.text[:100]}")
    else:
        print(f"Error fetching user: {research_response.text}")
else:
    print(f"Registration failed: {register_response.text[:100]}")

print("\n=== All Tests Complete ===")
