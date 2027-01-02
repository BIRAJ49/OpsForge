import io
import zipfile
from pathlib import Path

import pytest
from fastapi import UploadFile

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exceptions import PUBLIC_ERRORS
from app.models.user import User
from app.core.security import create_access_token, hash_password
from app.models.user import UserRole
from app.services.devops_recommendation_service import build_recommendations
from app.services.secret_scanner_service import masked_env_vars, scan_text_for_secrets
from app.services.stack_detector_service import detect_project
from app.services.upload_service import (
    ZIP_ENCRYPTED,
    cleanup_upload_path,
    extract_zip_upload,
)


def _zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    buffer.seek(0)
    return buffer.read()


def _verified_user_token(client, email="analyzer@example.com"):
    with SessionLocal() as db:
        user = User(
            name="Analyzer User",
            email=email,
            password_hash=hash_password("password-123"),
            role=UserRole.USER,
            is_verified=True,
            is_active=True,
        )
        db.add(user)
        db.flush()
        token = create_access_token(user)
        db.commit()
        return token


def _sample_project_zip() -> bytes:
    return _zip_bytes(
        {
            "frontend/package.json": '{"dependencies":{"@vitejs/plugin-react":"latest","vite":"latest","react":"latest"},"scripts":{"build":"vite build"}}',
            "frontend/vite.config.js": "export default {}",
            "backend/requirements.txt": "fastapi\nuvicorn\nsqlalchemy\npsycopg2-binary\nredis\n",
            "backend/app/main.py": "from fastapi import FastAPI\napp = FastAPI()\nDATABASE_URL='postgresql://user:pass@db/app'\nREDIS_URL='redis://redis:6379/0'\n",
            "backend/.env": "DATABASE_URL=postgresql://user:password@localhost/app\nJWT_SECRET_KEY=super-secret\n",
        }
    )


@pytest.mark.parametrize(
    ("top", "others", "paths"),
    [
        ("", {}, ("backend", "frontend")),
        ("shop-main/", {}, ("backend", "frontend")),
        # What macOS adds is not a part of the project.
        (
            "shop/",
            {"__MACOSX/shop/._backend": "x", ".DS_Store": "x"},
            ("backend", "frontend"),
        ),
        ("code/", {"README.md": "# Shop\n"}, ("code/backend", "code/frontend")),
    ],
)
def test_the_folder_around_the_code_does_not_count(
    tmp_path, monkeypatch, top, others, paths
):
    monkeypatch.setattr(settings, "UPLOAD_TEMP_DIR", str(tmp_path))
    with zipfile.ZipFile(io.BytesIO(_sample_project_zip())) as sample:
        code = {f"{top}{name}": sample.read(name) for name in sample.namelist()}
    upload = UploadFile(io.BytesIO(_zip_bytes(code | others)), filename="shop.zip")

    root, _ = extract_zip_upload(upload)

    found = detect_project(root)
    found_paths = found["backend_path"], found["frontend_path"]
    assert found_paths == paths
    cleanup_upload_path(root)
    assert list(tmp_path.iterdir()) == []


def test_zip_upload_success_analysis_and_generation(client):
    token = _verified_user_token(client)
    response = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "project_name": "Analyzer App",
            "environment": "dev",
            "deployment_type": "gitops",
            "upload_type": "zip",
        },
        files={"file": ("app.zip", _sample_project_zip(), "application/zip")},
    )
    assert response.status_code == 201
    data = response.json()["data"]
    analysis = data["analysis"]
    assert analysis["detected_project_type"] == "fullstack"
    assert "React" in analysis["detected_stack"]
    assert "FastAPI" in analysis["detected_stack"]
    assert "PostgreSQL" in analysis["detected_databases"]
    assert "Redis" in analysis["detected_cache"]
    assert analysis["detected_env_vars"]["DATABASE_URL"] == "********"

    project_id = data["project"]["id"]
    files_before_generation = client.get(
        f"/api/projects/{project_id}/generated-files",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert files_before_generation.status_code == 200
    assert files_before_generation.json()["data"] == []
    options = client.get(
        f"/api/projects/{project_id}/analysis/generate/options",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert options.status_code == 200
    assert any(
        item["file_path"] == ".github/workflows/ci-cd.yml"
        for item in options.json()["data"]
    )
    generated = client.post(
        f"/api/projects/{project_id}/generate-from-analysis",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert generated.status_code == 200
    paths = {item["file_path"] for item in generated.json()["data"]}
    assert "docker-compose.yml" in paths
    assert ".github/workflows/ci-cd.yml" not in paths
    assert "argocd/application.yaml" in paths
    assert "docs/risk-report.md" in paths

    explicitly_selected = client.post(
        f"/api/projects/{project_id}/generate-from-analysis",
        headers={"Authorization": f"Bearer {token}"},
        json={"selected_file_paths": [".github/workflows/ci-cd.yml"]},
    )
    assert explicitly_selected.status_code == 200
    assert [item["file_path"] for item in explicitly_selected.json()["data"]] == [
        ".github/workflows/ci-cd.yml"
    ]


def test_generation_options_filter_selected_files(client):
    token = _verified_user_token(client, "filtered-generation@example.com")
    response = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "project_name": "Filtered App",
            "security_scan_enabled": "false",
            "environment": "dev",
            "deployment_type": "gitops",
            "upload_type": "zip",
        },
        files={"file": ("app.zip", _sample_project_zip(), "application/zip")},
    )
    project_id = response.json()["data"]["project"]["id"]
    generated = client.post(
        f"/api/projects/{project_id}/generate-from-analysis",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "generate_docker": True,
            "generate_compose": False,
            "generate_kubernetes": False,
            "generate_helm": False,
            "generate_github_actions": True,
            "generate_argocd": True,
            "generate_terraform": False,
            "generate_env": True,
            "generate_readme": True,
            "run_security_check": False,
            "create_deployment_plan": False,
        },
    )
    assert generated.status_code == 200
    paths = {item["file_path"] for item in generated.json()["data"]}
    assert "frontend/Dockerfile" in paths
    assert "backend/Dockerfile" in paths
    assert ".github/workflows/ci-cd.yml" in paths
    assert ".env.example" in paths
    assert "README.md" in paths
    assert "docker-compose.yml" not in paths
    assert "argocd/application.yaml" not in paths
    assert "k8s/backend-deployment.yaml" not in paths
    assert "terraform/main.tf" not in paths
    assert "security/trivy.yaml" not in paths
    workflow = next(
        item
        for item in generated.json()["data"]
        if item["file_path"] == ".github/workflows/ci-cd.yml"
    )
    preview = client.get(
        f"/api/generated-files/{workflow['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert preview.status_code == 200
    assert "Scan repository with Trivy" not in preview.json()["data"]["content"]


def test_invalid_zip_rejection(client):
    token = _verified_user_token(client, "invalidzip@example.com")
    response = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "project_name": "Bad Zip",
            "environment": "dev",
            "deployment_type": "docker",
            "upload_type": "zip",
        },
        files={"file": ("bad.zip", b"not a zip", "application/zip")},
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID_UPLOAD"
    # Nothing is left of it: a project without code would show files that nobody asked for.
    projects = client.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert projects.json()["data"] == []


def _with_flag(archive: bytes, place: int, value: int) -> bytes:
    """Change one number in the two headers that a ZIP has for its only file."""
    changed = bytearray(archive)
    changed[archive.index(b"PK\x03\x04") + place] = value
    changed[archive.index(b"PK\x01\x02") + place + 2] = value
    return bytes(changed)


def _damaged(archive: bytes) -> bytes:
    start = archive.index(b"main.py") + len("main.py")
    return archive[:start] + b"\xff" * 8 + archive[start + 8 :]


@pytest.mark.parametrize(
    ("spoil", "code"),
    [
        (lambda archive: _with_flag(archive, 6, 1), "ZIP_ENCRYPTED"),
        # Packed with a method that Python does not know.
        (lambda archive: _with_flag(archive, 8, 9), "INVALID_UPLOAD"),
        (_damaged, "INVALID_UPLOAD"),
    ],
)
def test_a_zip_that_cannot_be_unpacked_says_why(client, spoil, code):
    token = _verified_user_token(client, "spoiled@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as content:
        content.writestr("main.py", "print(1)\n" * 50)
    response = client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": "Shop"},
        files={"file": ("shop.zip", spoil(archive.getvalue()), "application/zip")},
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == code
    assert list(Path(settings.UPLOAD_TEMP_DIR).glob("analysis-*")) == []


def test_a_scan_names_a_protected_zip_in_the_same_way():
    assert PUBLIC_ERRORS[(400, ZIP_ENCRYPTED)][0] == "ZIP_ENCRYPTED"


def test_path_traversal_zip_rejection(client):
    token = _verified_user_token(client, "traversal@example.com")
    response = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "project_name": "Traversal",
            "environment": "dev",
            "deployment_type": "docker",
            "upload_type": "zip",
        },
        files={
            "file": ("bad.zip", _zip_bytes({"../evil.txt": "x"}), "application/zip")
        },
    )
    assert response.status_code == 400
    assert "traversal" in response.json()["message"].lower()


def test_large_file_rejection(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    token = _verified_user_token(client, "large@example.com")
    response = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "project_name": "Large Zip",
            "environment": "dev",
            "deployment_type": "docker",
            "upload_type": "zip",
        },
        files={"file": ("large.zip", b"x" * (1024 * 1024 + 1), "application/zip")},
    )
    assert response.status_code == 413


def test_stack_detector_rule_coverage(tmp_path: Path):
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        '{"dependencies":{"vite":"latest","react":"latest","pg":"latest","redis":"latest"}}'
    )
    (tmp_path / "frontend" / "package-lock.json").write_text("{}")
    (tmp_path / "backend" / "requirements.txt").write_text(
        "fastapi\nsqlalchemy\npsycopg2\nredis\n"
    )
    (tmp_path / "backend" / "main.py").write_text(
        "from fastapi import FastAPI\nPORT=8080\nport: 3000\n"
    )
    result = detect_project(tmp_path)
    assert "React" in result["detected_stack"]
    assert "FastAPI" in result["detected_stack"]
    assert "PostgreSQL" in result["detected_databases"]
    assert "Redis" in result["detected_cache"]
    assert result["detected_ports"]["frontend"] == 5173
    assert result["detected_ports"]["backend"] == 8000
    assert result["detected_ports"]["detected"] == 8080


def test_secret_masking():
    fake_aws_key = "AKIA" + "1234567890ABCDEF"
    masked, warnings = scan_text_for_secrets(
        f"AWS_ACCESS_KEY_ID={fake_aws_key}\nDATABASE_URL=postgresql://user:pass@db/app",
        ".env",
    )
    env, env_warnings = masked_env_vars(
        "DATABASE_URL=postgresql://user:pass@db/app\nSAFE_FLAG=true", ".env"
    )
    assert "********" in masked
    assert warnings
    assert env["DATABASE_URL"] == "********"
    assert env["SAFE_FLAG"] == "********"
    assert env_warnings


def test_analysis_ownership_and_admin_access(client, admin_token):
    owner_token = _verified_user_token(client, "owner-analysis@example.com")
    other_token = _verified_user_token(client, "other-analysis@example.com")
    created = client.post(
        "/api/projects/upload",
        headers={"Authorization": f"Bearer {owner_token}"},
        data={
            "project_name": "Owned Analysis",
            "environment": "dev",
            "deployment_type": "gitops",
            "upload_type": "zip",
        },
        files={"file": ("app.zip", _sample_project_zip(), "application/zip")},
    ).json()["data"]
    project_id = created["project"]["id"]

    denied = client.get(
        f"/api/projects/{project_id}/analysis",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert denied.status_code == 404

    allowed = client.get(
        f"/api/projects/{project_id}/analysis",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert allowed.status_code == 200


def test_missing_github_actions_is_informational_not_a_risk_penalty():
    base = {"detected_project_type": "backend", "missing_devops_files": ["Dockerfile"]}
    without_workflow = build_recommendations(
        {**base, "missing_devops_files": ["Dockerfile", "GitHub Actions workflow"]}
    )
    baseline = build_recommendations(base)
    assert without_workflow["risk_score"] == baseline["risk_score"]
    assert without_workflow["recommended_files"] == ["Dockerfile"]
