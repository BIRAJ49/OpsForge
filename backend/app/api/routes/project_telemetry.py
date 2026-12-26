"""Owner-managed, write-only external telemetry connection credentials."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.permissions import bearer_scheme, get_current_user, project_for_user
from app.core.response import success_response
from app.schemas.project_telemetry import ExternalTelemetry
from app.services import project_telemetry_connection_service as service
from app.services.audit_service import record_audit

router = APIRouter(prefix="/monitoring", tags=["project telemetry"])
CONNECTION_PATH = "/projects/{project_id}/external-connection"
BODY_LIMIT = 2048
AUTH_ERRORS = {401: {"description": "Authentication required"}}
OWNER_ERRORS = {
    **AUTH_ERRORS,
    403: {"description": "Project owner required"},
    404: {"description": "Project not found"},
}
INGEST_ERRORS = {
    **AUTH_ERRORS,
    413: {"description": "Snapshot exceeds size limit"},
    422: {"description": "Invalid snapshot"},
    429: {"description": "Snapshot interval exceeded"},
}


def _owner_project(db, project_id, user):
    project = project_for_user(project_id, db, user)
    if project.owner_id != user.id:
        raise HTTPException(403, "Only the project owner can manage credentials")
    return project


def _no_store(message, data=None):
    response = success_response(message, data)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get(CONNECTION_PATH, responses=OWNER_ERRORS)
def connection_status(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return _no_store(
        "External telemetry connection loaded", service.status(db, project)
    )


@router.post(
    CONNECTION_PATH,
    responses={**OWNER_ERRORS, 409: {"description": "Project monitoring is disabled"}},
)
def rotate_connection(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = _owner_project(db, project_id, current_user)
    token = service.rotate(db, project)
    record_audit(
        db,
        user_id=current_user.id,
        action="external_telemetry_rotate",
        resource_type="project",
        resource_id=project_id,
    )
    db.commit()
    return _no_store("New write-only telemetry credential", {"token": token})


@router.delete(CONNECTION_PATH, responses=OWNER_ERRORS)
def revoke_connection(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = _owner_project(db, project_id, current_user)
    service.revoke(db, project)
    record_audit(
        db,
        user_id=current_user.id,
        action="external_telemetry_revoke",
        resource_type="project",
        resource_id=project_id,
    )
    db.commit()
    return _no_store("External telemetry connection revoked")


async def _read_snapshot(request: Request) -> ExternalTelemetry:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > BODY_LIMIT:
            raise HTTPException(413, "Telemetry snapshot too large")
        body.extend(chunk)
    try:
        return ExternalTelemetry.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid telemetry snapshot") from None


@router.post(
    "/external/{project_id}/snapshots",
    responses=INGEST_ERRORS,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": ExternalTelemetry.model_json_schema()}
            },
        }
    },
)
async def receive_snapshot(
    project_id: int,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    if credentials is None:
        raise HTTPException(401, "Telemetry credential required")
    snapshot = await _read_snapshot(request)
    await run_in_threadpool(
        service.receive, db, project_id, credentials.credentials, snapshot
    )
    return _no_store("External telemetry snapshot accepted")
