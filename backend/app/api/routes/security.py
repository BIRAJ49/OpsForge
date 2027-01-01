from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.security_scan import SecurityScan
from app.models.project import Project
from app.models.user import UserRole
from app.schemas.security_scan import SecurityScanOut, SecurityScanSummary
from app.services.audit_service import record_audit
from app.services.trivy_service import scan_project, scanner_available
from app.services.integration_service import get_user_secret

router = APIRouter(prefix="/security", tags=["security"])
SCAN_ERRORS = {
    400: {"description": "The scan type, repository or ZIP cannot be used"},
    404: {"description": "Project not found"},
    409: {"description": "Scans are off, or the project has nothing to scan yet"},
    413: {"description": "The code is too large to scan"},
    429: {"description": "Another scan is running"},
    503: {"description": "The scanner is not available on this server"},
}


@router.get("/scanner")
def scanner(db: Session = Depends(get_db), _=Depends(get_current_user)):
    release_connection(db)
    return success_response("Scanner status loaded", {"available": scanner_available()})


@router.post("/scan/project/{project_id}", responses=SCAN_ERRORS)
def scan(
    project_id: int,
    request: Request,
    scan_type: Literal[
        "image", "dependencies", "configuration", "secrets", "source"
    ] = "image",
    archive: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not project.security_scan_enabled:
        raise HTTPException(409, "Security scanning is disabled for this project")
    token = get_user_secret(db, "github", current_user)
    result = scan_project(db, project, scan_type, token, archive)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Security scan",
        resource_type="security_scan",
        resource_id=result.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Security scan report created",
        SecurityScanOut.model_validate(result).model_dump(),
        201,
    )


@router.get("/scans")
def scans(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    stmt = (
        select(SecurityScan)
        .join(Project, SecurityScan.project_id == Project.id)
        .order_by(SecurityScan.created_at.desc(), SecurityScan.id.desc())
    )
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(Project.owner_id == current_user.id)
    rows = db.scalars(stmt).all()
    return success_response(
        "Security scans loaded",
        [SecurityScanSummary.model_validate(row).model_dump() for row in rows],
    )


@router.get("/scans/{scan_id}")
def scan_detail(
    scan_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    scan = db.get(SecurityScan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Security scan not found")
    project_for_user(scan.project_id, db, current_user)
    return success_response(
        "Security scan loaded", SecurityScanOut.model_validate(scan).model_dump()
    )
