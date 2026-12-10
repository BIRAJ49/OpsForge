def test_repository_creation_requires_github_connection(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    response = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Example",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    project_id = response.json()["data"]["id"]
    for action in ("create-repo", "push-generated-files"):
        response = client.post(
            f"/api/projects/{project_id}/github/{action}", headers=headers
        )
        assert response.status_code == 409
        assert response.json()["error_code"] == "GITHUB_CONNECTION_REQUIRED"
