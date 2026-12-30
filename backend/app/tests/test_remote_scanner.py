"""The separate scanner, and the backend that sends its scans there."""

import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app import scanner as scanner_app
from app.core.config import settings
from app.services import remote_scanner
from app.services import trivy_service as service
from app.tests import test_security_multiscan as local

scanner = local.scanner
shop = local.shop
ADDRESS = "http://scanner.test"
VULNERABLE = {"VulnerabilityID": "CVE-2026-0001", "Severity": "HIGH"}


@pytest.fixture
def separate():
    return TestClient(scanner_app.app, base_url=ADDRESS)


@pytest.fixture
def connected(separate, monkeypatch):
    """The backend reaches the scanner over HTTP, without a real network."""

    def send(method):
        def call(address, timeout, **content):
            assert timeout > 0
            return getattr(separate, method)(address, **content)

        return call

    monkeypatch.setattr(settings, "SCANNER_URL", ADDRESS)
    monkeypatch.setattr(remote_scanner.httpx, "get", send("get"))
    monkeypatch.setattr(remote_scanner.httpx, "post", send("post"))


def folder_with(tmp_path, **files):
    folder = tmp_path / "code"
    folder.mkdir()
    for name, text in files.items():
        (folder / name.replace("_", ".")).write_text(text)
    return folder


def test_code_is_scanned_by_the_separate_scanner(connected, scanner, tmp_path):
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    folder = folder_with(tmp_path, app_py="print()")
    (folder / "link.txt").symlink_to(outside)
    found = {"RuleID": "token", "Severity": "HIGH", "Match": "hidden"}
    scanner.finds({"Target": "app.py", "Secrets": [found]})

    [group] = remote_scanner.scan("source", str(folder), folder, 30)

    assert group["Secrets"] == [{"RuleID": "token", "Severity": "HIGH"}]
    [call] = scanner.calls
    assert call["files"] == {"app.py": "print()"}
    assert list((tmp_path / "uploads").iterdir()) == []


def test_image_is_scanned_by_name(connected, scanner):
    scanner.finds({"Target": local.BACKEND, "Vulnerabilities": [VULNERABLE]})
    [group] = remote_scanner.scan("image", local.BACKEND, None, 30)
    assert group["Vulnerabilities"] == [VULNERABLE]
    assert scanner.calls[0]["arguments"][-1] == local.BACKEND


def test_project_scan_uses_the_address(shop, monkeypatch):
    sent = []

    def scan(scan_type, target, folder, timeout):
        sent.append((scan_type, folder and folder.is_dir(), timeout > 0))
        return [{"Target": "app.py", "Vulnerabilities": [VULNERABLE]}]

    monkeypatch.setattr(settings, "SCANNER_URL", ADDRESS)
    monkeypatch.setattr(remote_scanner, "is_ready", lambda: True)
    monkeypatch.setattr(remote_scanner, "scan", scan)
    result = shop.scanned("source", local.zipped(app_py=""))
    local.make_file(shop.id, "k8s/backend.yaml", f"image: {local.BACKEND}\n")
    shop.scanned("image")

    assert (result["status"], local.counts(result)) == ("completed", [0, 1, 0, 0])
    assert sent == [("source", True, True), ("image", None, True)]


def test_failed_scan_is_not_a_clean_result(connected, scanner, tmp_path):
    folder = folder_with(tmp_path, app_py="")
    scanner.answers("", code=1)
    assert remote_scanner.scan("source", str(folder), folder, 30) is None
    assert remote_scanner.scan("source", str(folder), folder, 0) is None
    # The separate scanner is busy.
    scanner.finds()
    with service.one_at_a_time():
        assert remote_scanner.scan("source", str(folder), folder, 30) is None
    assert remote_scanner.scan("source", str(folder), folder, 30) == []


def test_unreachable_scanner_is_unavailable(monkeypatch, tmp_path):
    def refuse(*_, **__):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(settings, "SCANNER_URL", ADDRESS)
    monkeypatch.setattr(remote_scanner.httpx, "get", refuse)
    monkeypatch.setattr(remote_scanner.httpx, "post", refuse)
    assert service.scanner_available() is False
    assert remote_scanner.scan("image", local.BACKEND, None, 30) is None


def test_health_tells_whether_trivy_is_there(connected, scanner, monkeypatch):
    assert service.scanner_available() is True
    monkeypatch.setattr(settings, "TRIVY_PATH", "/missing/trivy")
    assert service.scanner_available() is False


@pytest.mark.parametrize(
    "image", ["postgres:16", "ghcr.io/shop", "--config=/x", "ghcr.io/a/b:1 --debug"]
)
def test_only_published_images_are_scanned(separate, scanner, image):
    response = separate.post("/scan/image", params={"image": image})
    assert response.status_code == 400
    assert not (scanner.folder / "calls").exists()


def test_unsafe_requests_are_refused(separate, scanner):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("../escape.txt", "")

    def send(path, data):
        files = {"archive": ("source.zip", data, "application/zip")}
        return separate.post(path, files=files).status_code

    assert send("/scan/source", content.getvalue()) == 400
    assert send("/scan/source", b"not a zip") == 400
    assert send("/scan/everything", content.getvalue()) == 422
    assert send("/scan/source?timeout=9999", content.getvalue()) == 422
    assert not (scanner.folder / "calls").exists()
    assert json.loads(separate.get("/openapi.json").text) == {"detail": "Not Found"}
