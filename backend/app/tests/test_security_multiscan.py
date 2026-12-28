"""Security scans through the API, with a stand-in for the Trivy program."""

import io
import json
import sys
import zipfile
from pathlib import Path
from secrets import token_hex

import pytest
from sqlalchemy import select

from app.api.routes import security as routes
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.services import trivy_service as service
from app.tests.test_chatbot_foundation import make_file, make_project, token_for

REPOSITORY = "https://github.com/example/shop"
BACKEND = "ghcr.io/example/shop-backend:latest"
FRONTEND = "ghcr.io/example/shop-frontend:latest"
PROGRAM = """#!{python} -I
import json, os, sys, time
from pathlib import Path

folder = Path(__file__).parent
target = Path(sys.argv[-1])
files = {{
    str(path.relative_to(target)): path.read_text()
    for path in target.rglob("*") if path.is_file()
}}
call = dict(
    arguments=sys.argv[1:], environment=dict(os.environ), folder=os.getcwd(), files=files
)
with (folder / "calls").open("a") as calls:
    calls.write(json.dumps(call) + chr(10))
answers = json.loads((folder / "answers.json").read_text())
answer = answers.get(sys.argv[-1], answers["any"])
time.sleep(answer["delay"])
Path(sys.argv[sys.argv.index("--output") + 1]).write_text(answer["report"])
sys.exit(answer["code"])
"""


class Scanner:
    """Answers like Trivy 0.73 and remembers how it was called."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.program = folder / "trivy"
        self.program.write_text(PROGRAM.format(python=sys.executable))
        self.program.chmod(0o755)
        self.saved = {}
        self.finds()

    def answers(self, report, target="any", code=0, delay=0):
        self.saved[target] = {"report": report, "code": code, "delay": delay}
        (self.folder / "answers.json").write_text(json.dumps(self.saved))

    def finds(self, *groups, target="any"):
        report = {"SchemaVersion": 2, "ArtifactType": "filesystem"}
        if groups:
            report["Results"] = groups
        self.answers(json.dumps(report), target)

    @property
    def calls(self):
        return [json.loads(line) for line in (self.folder / "calls").open()]


@pytest.fixture
def scanner(tmp_path, monkeypatch):
    fake = Scanner(tmp_path)
    monkeypatch.setattr(settings, "TRIVY_ENABLED", True)
    monkeypatch.setattr(settings, "TRIVY_PATH", str(fake.program))
    monkeypatch.setattr(settings, "UPLOAD_TEMP_DIR", str(tmp_path / "uploads"))
    return fake


class Shop:
    def __init__(self, client):
        self.client = client
        self.headers = token_for(client, "shop@example.com")
        self.id = make_project(client, self.headers, "Shop")

    def scan(self, scan_type, archive=None):
        return self.client.post(
            f"/api/security/scan/project/{self.id}",
            params={"scan_type": scan_type},
            headers=self.headers,
            files={"archive": archive} if archive else None,
        )

    def scanned(self, scan_type, archive=None):
        response = self.scan(scan_type, archive)
        assert response.status_code == 201, response.text
        return response.json()["data"]

    def update(self, **values):
        with SessionLocal() as db:
            project = db.get(Project, self.id)
            for name, value in values.items():
                setattr(project, name, value)
            db.commit()


@pytest.fixture
def shop(client):
    return Shop(client)


def option(call, name):
    return call["arguments"][call["arguments"].index(name) + 1]


def zipped(**files):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name, text in files.items():
            archive.writestr(name.replace("__", "/"), text)
    return "shop.zip", content.getvalue(), "application/zip"


def counts(scan):
    return [scan[f"{name}_count"] for name in ("critical", "high", "medium", "low")]


def test_configuration_scan_reads_the_generated_files(shop, scanner):
    make_file(shop.id, "k8s/deployment.yaml", "kind: Deployment")
    scanner.finds(
        {
            "Target": "k8s/deployment.yaml",
            "Misconfigurations": [
                {
                    "ID": "KSV-0014",
                    "Title": "Root file system is not read-only",
                    "Severity": "HIGH",
                    "Message": "Container 'backend' of Deployment 'shop'",
                    "CauseMetadata": {"StartLine": 19, "Code": {"Lines": ["x"]}},
                },
                {"ID": "NEW-0001", "Severity": "UNKNOWN"},
            ],
        }
    )

    scan = shop.scanned("configuration")

    assert (scan["status"], counts(scan)) == ("completed", [0, 1, 0, 0])
    report = scan["result_json"]
    assert report["ArtifactName"] == "Generated deployment files"
    assert report["UnknownCount"] == 1
    [group] = report["Results"]
    assert group["Target"] == "k8s/deployment.yaml"
    assert group["Misconfigurations"][0] == {
        "ID": "KSV-0014",
        "Title": "Root file system is not read-only",
        "Severity": "HIGH",
        "StartLine": 19,
    }
    [call] = scanner.calls
    assert call["files"] == {"k8s/deployment.yaml": "kind: Deployment"}
    assert option(call, "--scanners") == "misconfig,secret"
    with SessionLocal() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "Security scan"))
        assert entry.resource_id == str(scan["id"])


@pytest.mark.parametrize(
    "scan_type,scanners",
    [
        ("dependencies", "vuln"),
        ("secrets", "secret"),
        ("source", "vuln,misconfig,secret"),
    ],
)
def test_uploaded_code_cannot_steer_the_scanner(shop, scanner, scan_type, scanners):
    code = zipped(main_tf='module "x" {}', app__pom_xml="<project/>")

    scan = shop.scanned(scan_type, code)

    # Trivy leaves "Results" out of a clean report.
    assert (scan["status"], counts(scan)) == ("completed", [0, 0, 0, 0])
    assert scan["result_json"]["ArtifactName"] == "Uploaded ZIP"
    [call] = scanner.calls
    assert set(call["files"]) == {"main_tf", "app/pom_xml"}
    assert option(call, "--scanners") == scanners
    # Maven repositories and Terraform modules may name any address.
    assert "--offline-scan" in call["arguments"]
    assert "terraform" not in option(call, "--misconfig-scanners").split(",")
    # Settings files are read from the working folder, never from the uploaded code.
    assert not Path(call["folder"]).is_relative_to(call["arguments"][-1])
    assert not {"JWT_SECRET_KEY", "DATABASE_URL"} & set(call["environment"])
    assert list(Path(settings.UPLOAD_TEMP_DIR).iterdir()) == []


def test_repository_scan_uses_the_callers_connection(shop, scanner, monkeypatch):
    token = token_hex(8)
    snapshot = Path(settings.UPLOAD_TEMP_DIR) / "analysis-1" / "example-shop"

    def download(url, token):
        downloads.append((url, token))
        snapshot.mkdir(parents=True)
        return snapshot

    downloads = []
    monkeypatch.setattr(service, "clone_github_repo", download)
    monkeypatch.setattr(routes, "get_user_secret", lambda *_: token)
    shop.update(github_repo_url=REPOSITORY)

    scan = shop.scanned("source")

    assert scan["result_json"]["ArtifactName"] == "example/shop (default branch)"
    assert downloads == [(REPOSITORY, token)]
    assert not snapshot.exists()


def test_image_scan_covers_every_published_image(shop, scanner):
    for name, image in (("backend", BACKEND), ("frontend", FRONTEND)):
        make_file(shop.id, f"k8s/{name}.yaml", f"          image: {image}\n")
    make_file(shop.id, "k8s/postgres.yaml", "          image: postgres:16-alpine\n")
    vulnerable = {"VulnerabilityID": "CVE-2026-0001", "Severity": "CRITICAL"}
    scanner.finds({"Target": BACKEND, "Vulnerabilities": [vulnerable]}, target=BACKEND)

    scan = shop.scanned("image")

    assert (scan["status"], counts(scan)) == ("completed", [1, 0, 0, 0])
    assert scan["result_json"]["ArtifactName"] == f"{BACKEND}, {FRONTEND}"
    assert [call["arguments"][-1] for call in scanner.calls] == [BACKEND, FRONTEND]
    assert option(scanner.calls[0], "--image-src") == "remote"

    # One unreadable image makes the scan incomplete, but its findings still count.
    scanner.answers("", target=FRONTEND, code=1)
    scan = shop.scanned("image")
    assert (scan["status"], counts(scan)) == ("failed", [1, 0, 0, 0])


@pytest.mark.parametrize(
    "limit,answer",
    [
        ({}, {"report": "{}", "code": 1}),
        ({}, {"report": "not a report"}),
        ({}, {"report": "[]"}),
        ({}, {"report": '{"SchemaVersion": 1}'}),
        ({"MAX_REPORT_BYTES": 10}, {"report": '{"SchemaVersion": 2}'}),
        ({"TIMEOUT_SECONDS": 0.1}, {"report": '{"SchemaVersion": 2}', "delay": 30}),
    ],
    ids=["exit code", "not JSON", "not an object", "old format", "too big", "too slow"],
)
def test_a_broken_run_is_never_a_clean_result(
    shop, scanner, monkeypatch, limit, answer
):
    for name, value in limit.items():
        monkeypatch.setattr(service, name, value)
    scanner.answers(**answer)
    assert shop.scanned("source", zipped(app_py=""))["status"] == "failed"


@pytest.mark.parametrize(
    "scan_type,project,status,code",
    [
        ("image", {}, 409, "SCAN_FILES_REQUIRED"),
        ("configuration", {}, 409, "SCAN_FILES_REQUIRED"),
        ("source", {}, 409, "SCAN_SOURCE_REQUIRED"),
        ("source", {"security_scan_enabled": False}, 409, "SCAN_DISABLED"),
        ("everything", {}, 422, "VALIDATION_ERROR"),
    ],
)
def test_refusals_say_what_is_missing(shop, scanner, scan_type, project, status, code):
    shop.update(**project)
    response = shop.scan(scan_type)
    assert (response.status_code, response.json()["error_code"]) == (status, code)
    assert not (scanner.folder / "calls").exists()


def test_zip_is_only_for_code_scans(shop, scanner):
    assert shop.scan("image", zipped(app_py="")).status_code == 400
    broken = ("shop.zip", b"not a zip", "application/zip")
    assert shop.scan("source", broken).status_code == 400
    # A refused scan does not block the next one.
    assert shop.scanned("source", zipped(app_py=""))["status"] == "completed"


def test_only_one_scan_runs_at_a_time(shop, scanner):
    with service._one_at_a_time():
        response = shop.scan("source", zipped(app_py=""))
    assert response.status_code == 429
    assert response.json()["error_code"] == "SCAN_RUNNING"


def test_page_can_tell_whether_scans_are_possible(shop, scanner, monkeypatch):
    def available():
        response = shop.client.get("/api/security/scanner", headers=shop.headers)
        return response.json()["data"]["available"]

    assert available() is True
    monkeypatch.setattr(settings, "TRIVY_PATH", "/missing/trivy")
    assert available() is False
    monkeypatch.setattr(settings, "TRIVY_PATH", str(scanner.program))
    monkeypatch.setattr(settings, "TRIVY_ENABLED", False)
    assert available() is False
    response = shop.scan("source", zipped(app_py=""))
    assert response.status_code == 503
    assert response.json()["error_code"] == "SCANNER_UNAVAILABLE"


def test_findings_are_loaded_one_scan_at_a_time(shop, scanner):
    secret = {"RuleID": "aws-access-key-id", "Severity": "CRITICAL", "Match": "hidden"}
    scanner.finds({"Target": "app.py", "Secrets": [{**secret, "StartLine": 4}]})
    scan = shop.scanned("secrets", zipped(app_py=""))

    def read(path, headers=shop.headers):
        return shop.client.get(f"/api/security/scans{path}", headers=headers)

    [listed] = read("").json()["data"]
    assert (listed["critical_count"], listed["result_json"]["Results"]) == (1, [])
    assert listed["result_json"]["ArtifactName"] == "Uploaded ZIP"
    detail = read(f"/{scan['id']}")
    [group] = detail.json()["data"]["result_json"]["Results"]
    assert group["Target"] == "app.py"
    assert group["Secrets"] == [
        {"RuleID": "aws-access-key-id", "Severity": "CRITICAL", "StartLine": 4}
    ]
    assert "hidden" not in detail.text
    stranger = token_for(shop.client, "stranger@example.com")
    assert read(f"/{scan['id']}", stranger).status_code in {403, 404}
    assert read("", stranger).json()["data"] == []
