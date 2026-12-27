import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.services import trivy_service as service
from app.utils.scan_report import public_scan_report


@pytest.fixture
def scanner(monkeypatch):
    monkeypatch.setattr(service.settings, "TRIVY_ENABLED", True)
    monkeypatch.setattr(service.shutil, "which", lambda _: "/bin/trivy")
    process = MagicMock(
        return_value=SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "Results": [
                        {
                            "Vulnerabilities": [
                                {"Severity": "HIGH", "VulnerabilityID": "CVE-test"}
                            ],
                            "Misconfigurations": [{"Severity": "MEDIUM", "ID": "TEST"}],
                            "Secrets": [
                                {
                                    "Severity": "CRITICAL",
                                    "RuleID": "test",
                                    "Match": "private-value",
                                }
                            ],
                        }
                    ]
                }
            ),
        )
    )
    monkeypatch.setattr(service.subprocess, "run", process)
    return process


@pytest.mark.parametrize(
    "mode,scanners",
    [
        ("source", "vuln,misconfig,secret"),
        ("dependencies", "vuln"),
        ("secrets", "secret"),
    ],
)
def test_source_scan_uses_filesystem_and_cleans_snapshot(
    monkeypatch, scanner, tmp_path, mode, scanners
):
    project = SimpleNamespace(id=1, github_repo_url="https://github.com/example/repo")
    clone = MagicMock(return_value=tmp_path)
    cleanup = MagicMock()
    monkeypatch.setattr(service, "clone_github_repo", clone)
    monkeypatch.setattr(service, "cleanup_upload_path", cleanup)
    scan = service.scan_project(MagicMock(), project, mode, "token")
    command = scanner.call_args.args[0]
    assert command[1] == "fs"
    assert command[command.index("--scanners") + 1] == scanners
    assert scan.status == "completed"
    assert scan.critical_count == scan.high_count == scan.medium_count == 1
    assert "private-value" not in json.dumps(scan.result_json)
    cleanup.assert_called_once_with(tmp_path)
    clone.assert_called_once_with(project.github_repo_url, token="token")


def test_config_scan_confined_to_generated_files(scanner):
    db = MagicMock()
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(file_path="k8s/deploy.yaml", content="kind: Deployment")
    ]
    project = SimpleNamespace(id=1)
    scan = service.scan_project(db, project, "configuration")
    assert scan.status == "completed"
    assert scanner.call_args.args[0][1] == "fs"
    db.scalars.return_value.all.return_value[0].file_path = "../outside.yaml"
    with pytest.raises(HTTPException):
        service.scan_project(db, project, "configuration")


def test_bad_scan_type_and_secret_redaction(scanner):
    project = SimpleNamespace(id=1)
    db = MagicMock()
    with pytest.raises(HTTPException):
        service.scan_project(db, project, "unknown")
    report = public_scan_report(
        {
            "Results": [
                {
                    "Secrets": [
                        {
                            "RuleID": "key",
                            "Match": "hidden",
                            "Code": {"Lines": ["hidden"]},
                        }
                    ]
                }
            ]
        }
    )
    assert report["Results"][0]["Secrets"] == [{"RuleID": "key"}]
