from unittest.mock import Mock

from fastapi import HTTPException
from app.api.routes import project_analysis
from app.services.github_repo_analyzer_service import BRANCH_INVALID, BRANCH_NOT_FOUND

IMPORT_FAILED = "GITHUB_IMPORT_FAILED"


def create_project(client, headers):
    return client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Generation example",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    ).json()["data"]["id"]


def test_generated_file_routes_and_exports(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    project = create_project(client, headers)
    base = f"/api/projects/{project}"
    options = client.get(f"{base}/generate/options", headers=headers)
    assert options.status_code == 200
    assert options.json()["data"]
    for selection in ([], ["invalid.file"]):
        assert (
            client.post(
                f"{base}/generate",
                headers=headers,
                json={"selected_file_paths": selection},
            ).status_code
            == 400
        )
    result = client.post(f"{base}/generate", headers=headers)
    assert result.status_code == 200
    file_id = result.json()["data"][0]["id"]
    assert client.get(f"{base}/generated-files", headers=headers).status_code == 200
    assert client.get(f"{base}/result", headers=headers).status_code == 200
    for path in (
        f"/api/generated-files/{file_id}",
        f"/api/generated-files/{file_id}/download",
    ):
        assert client.get(path, headers=headers).status_code == 200
    assert client.get(f"{base}/download/zip", headers=headers).content.startswith(b"PK")
    assert client.get(f"{base}/download/pdf", headers=headers).content.startswith(
        b"%PDF"
    )
    for path in ("/api/generated-files/999999", "/api/generated-files/999999/download"):
        assert client.get(path, headers=headers).status_code == 404


def test_analysis_missing_and_import_failures(client, admin_token, monkeypatch):
    headers = {"Authorization": f"Bearer {admin_token}"}
    project = create_project(client, headers)
    base = f"/api/projects/{project}"
    assert client.post(f"{base}/analyze", headers=headers).status_code == 400
    assert (
        client.post(f"{base}/analyze-github-repo", headers=headers, json={}).status_code
        == 400
    )
    for path in ("analysis", "analysis/files", "analysis/generate/options"):
        assert client.get(f"{base}/{path}", headers=headers).status_code == 404
    assert (
        client.put(
            f"{base}/analysis/profile", headers=headers, json={"project_profile": {}}
        ).status_code
        == 404
    )
    assert (
        client.post(f"{base}/generate-from-analysis", headers=headers).status_code
        == 404
    )
    assert (
        client.post(
            f"{base}/regenerate-file", headers=headers, json={"file_path": "Dockerfile"}
        ).status_code
        == 404
    )
    assert client.get(f"{base}/upload-status", headers=headers).status_code == 404
    for failure, expected, code in (
        (HTTPException(403, "internal diagnostic"), 403, IMPORT_FAILED),
        (RuntimeError("internal diagnostic"), 500, IMPORT_FAILED),
        (HTTPException(404, BRANCH_NOT_FOUND), 404, "GITHUB_IMPORT_BRANCH_NOT_FOUND"),
        (HTTPException(400, BRANCH_INVALID), 400, "GITHUB_BRANCH_INVALID"),
    ):
        monkeypatch.setattr(
            project_analysis, "clone_github_repo", Mock(side_effect=failure)
        )
        result = client.post(
            "/api/projects/import-from-github",
            headers=headers,
            json={
                "project_name": "Import example",
                "github_repo_url": "https://github.com/example/project",
            },
        )
        assert (result.status_code, result.json()["error_code"]) == (expected, code)
        assert "internal diagnostic" not in result.text


def test_import_analysis_and_regeneration_routes(
    client, admin_token, monkeypatch, tmp_path
):
    headers = {"Authorization": f"Bearer {admin_token}"}
    source = tmp_path / "source"
    source.mkdir()
    (source / "requirements.txt").write_text("fastapi\nuvicorn\n")
    (source / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    monkeypatch.setattr(
        project_analysis, "clone_github_repo", Mock(return_value=source)
    )
    cleanup = Mock()
    monkeypatch.setattr(project_analysis, "cleanup_upload_path", cleanup)
    imported = client.post(
        "/api/projects/import-from-github",
        headers=headers,
        json={
            "project_name": "Imported example",
            "github_repo_url": "https://github.com/example/project",
        },
    )
    assert imported.status_code == 201
    project = imported.json()["data"]["project"]["id"]
    base = f"/api/projects/{project}"
    assert client.get(f"{base}/upload-status", headers=headers).status_code == 200
    assert (
        client.post(f"{base}/analyze-github-repo", headers=headers, json={}).status_code
        == 200
    )
    assert cleanup.call_count == 2
    assert client.post(f"{base}/analyze", headers=headers).status_code == 200
    assert client.get(f"{base}/analysis/files", headers=headers).status_code == 200
    options = client.get(f"{base}/analysis/generate/options", headers=headers)
    assert options.status_code == 200
    analysis = client.get(f"{base}/analysis", headers=headers).json()["data"]
    profile = (
        analysis.get("project_profile")
        or analysis.get("analysis_json", {}).get("project_profile")
        or {}
    )
    assert (
        client.put(
            f"{base}/analysis/profile",
            headers=headers,
            json={"project_profile": profile},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{base}/generate-from-analysis",
            headers=headers,
            json={"selected_file_paths": []},
        ).status_code
        == 400
    )
    file_path = options.json()["data"][0]["file_path"]
    assert (
        client.post(
            f"{base}/generate-from-analysis",
            headers=headers,
            json={"selected_file_paths": [file_path]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{base}/regenerate-file", headers=headers, json={"file_path": file_path}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{base}/regenerate-file",
            headers=headers,
            json={"file_path": "invalid.file"},
        ).status_code
        == 400
    )
