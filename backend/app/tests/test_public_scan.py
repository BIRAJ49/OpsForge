from app.utils.scan_report import public_scan_report


def test_saved_scan_omits_diagnostics_and_preserves_findings():
    report = public_scan_report(
        {
            "stderr": "internal scanner failure",
            "Results": [
                {
                    "Vulnerabilities": [
                        {"VulnerabilityID": "CVE-TEST", "private": "internal"}
                    ]
                }
            ],
        }
    )
    assert report == {
        "Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-TEST"}]}]
    }


def test_scanner_statuses_and_safe_output(monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import pytest
    from fastapi import HTTPException
    from app.services import trivy_service as trivy

    db = MagicMock()
    project = SimpleNamespace(id=5, name="Example", registry_image=None)
    monkeypatch.setattr(trivy.settings, "TRIVY_ENABLED", False)
    with pytest.raises(HTTPException) as failure:
        trivy.scan_project(db, project)
    assert failure.value.status_code == 503
    monkeypatch.setattr(trivy.settings, "TRIVY_ENABLED", True)
    monkeypatch.setattr(trivy.shutil, "which", lambda _: "/bin/trivy")
    run = MagicMock()
    monkeypatch.setattr(trivy.subprocess, "run", run)
    run.return_value = SimpleNamespace(
        returncode=0,
        stdout=json.dumps(
            {
                "Results": [
                    {
                        "Type": "os",
                        "Vulnerabilities": [{"Severity": "HIGH", "PkgName": "example"}],
                    }
                ],
                "stderr": "private detail",
            }
        ),
    )
    result = trivy.scan_project(db, project)
    assert result.status == "completed"
    assert result.high_count == 1
    assert "stderr" not in result.result_json
    run.return_value = SimpleNamespace(returncode=1, stdout="invalid")
    assert trivy.scan_project(db, project).status == "failed"
    run.side_effect = subprocess.TimeoutExpired("trivy", 1)
    assert trivy.scan_project(db, project).status == "failed"
