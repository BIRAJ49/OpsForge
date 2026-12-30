"""The scanner as a program of its own: ``uvicorn app.scanner:app``.

It reads untrusted code, so it runs apart from the backend with its own memory and
network limits. It gets no password or token and keeps nothing. ``DATABASE_URL`` must
be set for the shared settings, but no database is used: ``sqlite://`` is enough.
"""

import re
from typing import Annotated, Literal

from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from app.services.trivy_service import (
    IMAGE,
    TIMEOUT_SECONDS,
    one_at_a_time,
    program_available,
    run_program,
)
from app.services.upload_service import cleanup_upload_path, extract_zip_upload
from app.utils.scan_report import public_scan_report

PUBLISHED_IMAGE = re.compile(r"ghcr\.io/[a-z0-9._/-]+:[\w.-]+")
Timeout = Annotated[float, Query(gt=0, le=TIMEOUT_SECONDS)]
ERRORS = {
    400: {"description": "The image or ZIP cannot be used"},
    413: {"description": "The code is too large to scan"},
    429: {"description": "Another scan is running"},
}

app = FastAPI(title="OpsForge scanner", docs_url=None, redoc_url=None, openapi_url=None)


def _answer(scan_type: str, target: str, timeout: float) -> dict:
    groups = run_program(scan_type, target, timeout)
    if groups is None:
        return {"results": None}
    # Secrets that were found and excerpts of the code never leave this program.
    return {"results": public_scan_report({"Results": groups})["Results"]}


@app.get("/health", responses={503: {"description": "Trivy is not installed"}})
def health():
    if not program_available():
        raise HTTPException(503, "Scanner unavailable")
    return {"status": "ready"}


@app.post("/scan/image", responses=ERRORS)
def scan_image(image: str, timeout: Timeout = TIMEOUT_SECONDS):
    if not PUBLISHED_IMAGE.fullmatch(image):
        raise HTTPException(400, "Unsupported image")
    with one_at_a_time():
        return _answer(IMAGE, image, timeout)


@app.post("/scan/{scan_type}", responses=ERRORS)
def scan_code(
    scan_type: Literal["dependencies", "configuration", "secrets", "source"],
    archive: Annotated[UploadFile, File()],
    timeout: Timeout = TIMEOUT_SECONDS,
):
    with one_at_a_time():
        folder, _ = extract_zip_upload(archive)
        try:
            return _answer(scan_type, str(folder), timeout)
        finally:
            cleanup_upload_path(folder)
