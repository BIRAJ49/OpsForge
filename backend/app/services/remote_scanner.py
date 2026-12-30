"""Scan in a separate process with its own limits, see ``app/scanner.py``."""

import logging
import tempfile
import zipfile
from pathlib import Path

import httpx

from app.core.config import settings

READY_TIMEOUT_SECONDS = 2
# Time to send the code and the answer, on top of the scan itself.
TRANSFER_SECONDS = 15


def is_ready() -> bool:
    try:
        answer = httpx.get(
            f"{settings.SCANNER_URL}/health", timeout=READY_TIMEOUT_SECONDS
        )
    except httpx.HTTPError:
        return False
    return answer.is_success


def _pack(folder: Path, archive) -> None:
    """Regular files only: a link could point at a file of this server."""
    with zipfile.ZipFile(
        archive, "w", zipfile.ZIP_DEFLATED, compresslevel=1, strict_timestamps=False
    ) as packed:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not path.is_symlink():
                packed.write(path, path.relative_to(folder))
    archive.seek(0)


def _send(scan_type: str, timeout: float, **content) -> list | None:
    answer = httpx.post(
        f"{settings.SCANNER_URL}/scan/{scan_type}",
        params={"timeout": round(timeout, 1), **content.pop("params", {})},
        timeout=timeout + TRANSFER_SECONDS,
        **content,
    )
    answer.raise_for_status()
    return answer.json()["results"]


def scan(
    scan_type: str, target: str, folder: Path | None, timeout: float
) -> list | None:
    """Trivy's result groups, or None when the scan did not finish properly."""
    if timeout <= 0:
        return None
    try:
        if folder is None:
            return _send(scan_type, timeout, params={"image": target})
        with tempfile.TemporaryFile() as archive:
            _pack(folder, archive)
            files = {"archive": ("source.zip", archive, "application/zip")}
            return _send(scan_type, timeout, files=files)
    except (httpx.HTTPError, OSError, ValueError, KeyError) as exc:
        logging.getLogger(__name__).warning(
            "Remote security scan failed reason=%s", type(exc).__name__
        )
        return None
