import logging
import json
import shutil
import subprocess
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from sqlalchemy import select
from app.models.generated_file import GeneratedFile
from app.services.github_repo_analyzer_service import (
    clone_github_repo,
    github_repo_parts,
)
from app.services.upload_service import cleanup_upload_path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.project import Project
from app.models.security_scan import SecurityScan
from app.utils.scan_report import public_scan_report


FINDING_GROUPS = ("Vulnerabilities", "Misconfigurations", "Secrets")
SCAN_MODES = {"image", "dependencies", "configuration", "secrets", "source"}


def _summarize(result: dict) -> dict:
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for result_item in result.get("Results", []):
        for group in FINDING_GROUPS:
            for item in result_item.get(group) or []:
                severity = item.get("Severity")
                if severity in counts:
                    counts[severity] += 1
    return counts


def _normalize_image_ref(image: str) -> str:
    if not image:
        return image
    if "/" not in image:
        return image
    parts = image.split("/")
    return "/".join([parts[0].lower(), *[part.lower() for part in parts[1:]]])


def _safe_default_image(project: Project) -> str:
    project_name = (
        re.sub(r"[^a-z0-9._-]+", "-", project.name.lower()).strip("-")
        or f"project-{project.id}"
    )
    image = settings.GHCR_IMAGE_FORMAT.replace("{project-name}", project_name).replace(
        "{tag}", "latest"
    )
    return _normalize_image_ref(image)


def _generated_snapshot(db, project, root):
    rows = db.scalars(
        select(GeneratedFile).where(GeneratedFile.project_id == project.id).limit(201)
    ).all()
    if not rows or len(rows) > 200:
        raise HTTPException(409, "Generate a supported set of deployment files first")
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
def _scan_target(db, project, scan_type, token):
    if scan_type == "image":
        image = (
            _normalize_image_ref(project.registry_image)
            if project.registry_image
            else _safe_default_image(project)
        )
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@-]{0,499}", image):
            raise HTTPException(400, "Image reference is invalid")
        yield "image", "vuln", image, image
        return
    if scan_type == "configuration":
        with tempfile.TemporaryDirectory(prefix="opsforge-config-scan-") as temp:
            root = Path(temp)
            _generated_snapshot(db, project, root)
            yield "fs", "misconfig,secret", str(root), "Generated deployment files"
        return
    if not project.github_repo_url:
        raise HTTPException(409, "Link a GitHub repository for source scanning")
    owner, repo = github_repo_parts(project.github_repo_url)
    root = clone_github_repo(project.github_repo_url, token=token)
    try:
        scanners = {
            "dependencies": "vuln",
            "secrets": "secret",
            "source": "vuln,misconfig,secret",
        }
        yield (
            "fs",
            scanners[scan_type],
            str(root),
            f"{owner}/{repo} (default-branch snapshot)",
        )
    finally:
        cleanup_upload_path(root)


def scan_project(
    db: Session, project: Project, scan_type: str = "image", token=None
) -> SecurityScan:
    if scan_type not in SCAN_MODES:
        raise HTTPException(400, "Unsupported scan type")
    if not settings.TRIVY_ENABLED or not shutil.which(settings.TRIVY_PATH):
        raise HTTPException(503, "Scanner unavailable")
    with _scan_target(db, project, scan_type, token) as (
        command,
        scanners,
        target,
        label,
    ):
        result, succeeded = _run_scan(command, scanners, target, label)
    counts = _summarize(result)
    scan = SecurityScan(
        project_id=project.id,
        scan_type=scan_type,
        status="completed" if succeeded else "failed",
        critical_count=counts["CRITICAL"],
        high_count=counts["HIGH"],
        medium_count=counts["MEDIUM"],
        low_count=counts["LOW"],
        result_json=public_scan_report(result),
    )
    db.add(scan)
    db.flush()
    return scan


def _run_scan(command, scanners, target, label):
    cmd = [
        settings.TRIVY_PATH,
        command,
        "--format",
        "json",
        "--no-progress",
        "--timeout",
        "5m",
        "--scanners",
        scanners,
        "--",
        target,
    ]
    try:
        completed = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=360
        )
    except subprocess.TimeoutExpired:
        logging.getLogger(__name__).warning("Scan timed out")
        completed = None
        result = {"ArtifactName": target, "error": "Trivy scan timed out"}
    else:
        try:
            result = json.loads(completed.stdout or "{}") if completed.stdout else {}
        except json.JSONDecodeError:
            result = {}
        if not isinstance(result, dict):
            result = {}
        if completed.returncode != 0 or not isinstance(result.get("Results"), list):
            logging.getLogger(__name__).warning(
                "Scan failed exit_status=%d", completed.returncode
            )
    if not isinstance(result, dict):
        result = {}
    result["ArtifactName"] = label
    valid = isinstance(result.get("Results"), list)
    return public_scan_report(result), bool(
        completed and completed.returncode == 0 and valid
    )
