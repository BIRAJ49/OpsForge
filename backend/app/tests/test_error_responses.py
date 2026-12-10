def test_validation_omits_rejected_password(client):
    response = client.post("/api/auth/login", json={"email": "user@example.com", "password": "short"})
    assert response.status_code == 422
    assert "short" not in response.text
    assert response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"


def test_framework_errors_preserve_protocol_headers(client):
    assert client.get("/api/projects").headers["www-authenticate"] == "Bearer"
    assert "POST" in client.get("/api/auth/login").headers["allow"]
