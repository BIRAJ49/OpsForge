"""Scan a project's images or files with Trivy and keep only safe finding details."""

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import release_connection
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.models.security_scan import SecurityScan
from app.services import remote_scanner
from app.services.github_repo_analyzer_service import (
    clone_github_repo,
    github_repo_parts,
)
from app.services.upload_service import cleanup_upload_path, extract_zip_upload
from app.utils.scan_report import FINDING_GROUPS, public_scan_report

IMAGE = "image"
CONFIGURATION = "configuration"
SCANNERS = {
    IMAGE: "vuln",
    "dependencies": "vuln",
    CONFIGURATION: "misconfig,secret",
    "secrets": "secret",
    "source": "vuln,misconfig,secret",
}
# Terraform is left out for code we did not generate: a module can name any address,
# and Trivy would call it from this server. --offline-scan does not prevent that.
SAFE_CHECKS = "dockerfile,kubernetes,helm,cloudformation,azure-arm,terraformplan-json"
# The scanner does not need the backend's database password or provider keys.
ENVIRONMENT = ("PATH", "HOME", "TMPDIR", "HTTPS_PROXY", "NO_PROXY")
TIMEOUT_SECONDS = 240  # The web proxy stops waiting after 300.
MAX_REPORT_BYTES = 16 * 1024 * 1024
PUBLISHED_IMAGE = re.compile(r"image: (ghcr\.io/[a-z0-9._/-]+:[\w.-]+)")
FILES_REQUIRED = "Generate a supported set of deployment files first"
_running = threading.Lock()


def program_available() -> bool:
    return settings.TRIVY_ENABLED and shutil.which(settings.TRIVY_PATH) is not None


def scanner_available() -> bool:
    if settings.SCANNER_URL:
        return remote_scanner.is_ready()
    return program_available()


def _count(report: dict) -> dict[str, int]:
    counts = dict.fromkeys(("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"), 0)
    for result in report["Results"]:
        for group in FINDING_GROUPS:
            for finding in result.get(group, []):
                severity = finding.get("Severity")
                counts[severity if severity in counts else "UNKNOWN"] += 1
    return counts


def _published_images(db: Session, project: Project) -> list[str]:
    """The images the generated workflow publishes, as the manifests name them."""
    manifests = db.scalars(
        select(GeneratedFile.content).where(
            GeneratedFile.project_id == project.id,
            GeneratedFile.file_path.startswith("k8s/"),
        )
    )
    images = {name for text in manifests for name in PUBLISHED_IMAGE.findall(text)}
    if not images:
        raise HTTPException(409, FILES_REQUIRED)
    return sorted(images)


def _generated_snapshot(db, project, root):
    rows = db.scalars(
        select(GeneratedFile).where(GeneratedFile.project_id == project.id).limit(201)
    ).all()
    if not rows or len(rows) > 200:
        raise HTTPException(409, FILES_REQUIRED)
    total = 0
    for row in rows:
        path = PurePosixPath(row.file_path)
        if (
            path.is_absolute()
            or ".." in path.parts
            or not path.parts
            or "\\" in row.file_path
            or len(path.parts) > 16
        ):
            raise HTTPException(409, "Generated file path is not supported")
        target = root.joinpath(*path.parts)
        data = row.content.encode("utf-8")
        total += len(data)
        if total > 5 * 1024 * 1024 or target.exists():
            raise HTTPException(
                409, "Generated file snapshot is too large or ambiguous"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


@contextmanager
def _source_code(project: Project, token: str | None, archive: UploadFile | None):
    if archive is not None:
        root, _ = extract_zip_upload(archive)
        label = "Uploaded ZIP"
    elif project.github_repo_url:
        owner, repo = github_repo_parts(project.github_repo_url)
        root = clone_github_repo(project.github_repo_url, token=token)
        label = f"{owner}/{repo} (default branch)"
    else:
        raise HTTPException(409, "Link a GitHub repository for source scanning")
    try:
        yield root, label
    finally:
        cleanup_upload_path(root)


@contextmanager
def _scan_target(db, project, scan_type, token, archive):
    """Yield the images or the folder to scan, with a name for the report."""
    if scan_type == IMAGE:
        images = _published_images(db, project)
        yield images, ", ".join(images)
    elif scan_type == CONFIGURATION:
        with tempfile.TemporaryDirectory(prefix="opsforge-config-scan-") as temp:
            _generated_snapshot(db, project, Path(temp))
            yield [temp], "Generated deployment files"
    else:
        with _source_code(project, token, archive) as (root, label):
            yield [str(root)], label


def _command(scan_type: str, target: str, report: Path) -> list[str]:
    options = ["--misconfig-scanners", SAFE_CHECKS]
    if scan_type == IMAGE:
        options = ["--image-src", "remote"]
    elif scan_type == CONFIGURATION:
        options = []
    return [
        settings.TRIVY_PATH,
        "image" if scan_type == IMAGE else "fs",
        "--format",
        "json",
        "--output",
        str(report),
        "--no-progress",
        "--list-all-pkgs=false",
        "--offline-scan",
        "--scanners",
        SCANNERS[scan_type],
        *options,
        "--",
        target,
    ]


def run_program(scan_type: str, target: str, timeout: float) -> list | None:
    """Return Trivy's result groups, or None when it did not finish properly."""
    environment = {name: os.environ[name] for name in ENVIRONMENT if name in os.environ}
    environment["TRIVY_DISABLE_TELEMETRY"] = "true"
    environment["TRIVY_SKIP_VERSION_CHECK"] = "true"
    # Its own folder, so a trivy.yaml in the scanned code cannot configure the scan.
    with tempfile.TemporaryDirectory(prefix="opsforge-scan-") as workspace:
        report = Path(workspace) / "report.json"
        try:
            subprocess.run(
                _command(scan_type, target, report),
                cwd=workspace,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=True,
            )
            if report.stat().st_size > MAX_REPORT_BYTES:
                raise ValueError("Report is too large")
            result = json.loads(report.read_bytes())
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            logging.getLogger(__name__).warning(
                "Security scan failed reason=%s", type(exc).__name__
            )
            return None
    if not isinstance(result, dict) or result.get("SchemaVersion") != 2:
        return None
    # Trivy leaves "Results" out when there is nothing to report.
    return result.get("Results") or []


def _run_scan(scan_type: str, target: str, timeout: float) -> list | None:
    if settings.SCANNER_URL:
        folder = None if scan_type == IMAGE else Path(target)
        return remote_scanner.scan(scan_type, target, folder, timeout)
    return run_program(scan_type, target, timeout)


@contextmanager
def one_at_a_time():
    if not _running.acquire(blocking=False):
        raise HTTPException(429, "Another security scan is running")
    try:
        yield
    finally:
        _running.release()


def scan_project(
    db: Session,
    project: Project,
    scan_type: str = IMAGE,
    token: str | None = None,
    archive: UploadFile | None = None,
) -> SecurityScan:
    if scan_type not in SCANNERS:
        raise HTTPException(400, "Unsupported scan type")
    if archive is not None and scan_type in {IMAGE, CONFIGURATION}:
        raise HTTPException(400, "This scan does not use an uploaded ZIP")
    release_connection(db)
    if not scanner_available():
        raise HTTPException(503, "Scanner unavailable")
    with (
        one_at_a_time(),
        _scan_target(db, project, scan_type, token, archive) as (targets, label),
    ):
        release_connection(db)
        deadline = time.monotonic() + TIMEOUT_SECONDS
        reports = [
            _run_scan(scan_type, target, max(0, deadline - time.monotonic()))
            for target in targets
        ]
    groups = [group for report in reports for group in report or []]
    result = public_scan_report({"ArtifactName": label, "Results": groups})
    counts = _count(result)
    scan = SecurityScan(
        project_id=project.id,
        scan_type=scan_type,
        status="failed" if None in reports else "completed",
        critical_count=counts["CRITICAL"],
        high_count=counts["HIGH"],
        medium_count=counts["MEDIUM"],
        low_count=counts["LOW"],
        result_json={**result, "UnknownCount": counts["UNKNOWN"]},
    )
    db.add(scan)
    db.flush()
    return scan
