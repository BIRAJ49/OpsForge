"""Owner-managed, write-only external telemetry connection credentials."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import bearer_scheme, get_current_user, project_for_user
from app.core.response import success_response
from app.schemas.external_project_logs import ExternalLogReport
from app.schemas.project_telemetry import ExternalTelemetry
from app.services import external_project_logs_service as logs_service
from app.services import project_telemetry_connection_service as service
from app.services.audit_service import record_audit
from app.services.reporter_manifest_service import reporter_manifest

router = APIRouter(prefix="/monitoring", tags=["project telemetry"])
CONNECTION_PATH = "/projects/{project_id}/external-connection"
BODY_LIMIT = 2048
LOG_BODY_LIMIT = 24 * 1024
LOG_PATH = "/projects/{project_id}/external-logs"
LOG_REPORT_SCHEMA = ExternalLogReport.model_json_schema()
LOG_REPORT_SCHEMA["properties"]["rows"]["items"] = LOG_REPORT_SCHEMA.pop("$defs")[
    "ExternalLogLine"
]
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


@router.get("/reporter/{namespace}.yaml")
def cluster_reporter(
    namespace: Annotated[
        str, Path(max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
    ],
) -> Response:
    """What `kubectl apply` installs. It holds no secret, so everybody can read it first."""
    return Response(reporter_manifest(namespace), media_type="text/plain")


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


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


async def _read_report(request: Request, credentials: Credentials, model, limit: int):
    if credentials is None:
        raise HTTPException(401, "Telemetry credential required")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, "External report too large")
        body.extend(chunk)
    try:
        return model.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid external report") from None


# These come before the database in each route: a slow sender must not keep a place there.
async def _snapshot(request: Request, credentials: Credentials) -> ExternalTelemetry:
    return await _read_report(request, credentials, ExternalTelemetry, BODY_LIMIT)


async def _log_report(request: Request, credentials: Credentials) -> ExternalLogReport:
    return await _read_report(request, credentials, ExternalLogReport, LOG_BODY_LIMIT)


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
def receive_snapshot(
    project_id: int,
    credentials: Credentials,
    snapshot: Annotated[ExternalTelemetry, Depends(_snapshot)],
    db: Session = Depends(get_db),
):
    service.receive(db, project_id, credentials.credentials, snapshot)
    return _no_store("External telemetry snapshot accepted")


@router.get(LOG_PATH, responses=OWNER_ERRORS)
def external_log_status(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return _no_store("External logs loaded", logs_service.status(db, project))


def _change_log_sharing(db, project_id, user, enabled):
    project = _owner_project(db, project_id, user)
    logs_service.set_enabled(db, project, enabled)
    record_audit(
        db,
        user_id=user.id,
        action="external_logs_enable" if enabled else "external_logs_disable",
        resource_type="project",
        resource_id=project_id,
    )
    db.commit()
    return _no_store("External log sharing updated", logs_service.status(db, project))


LOG_OWNER_ERRORS = {**OWNER_ERRORS, 409: {"description": "Connection required"}}


@router.post(LOG_PATH, responses=LOG_OWNER_ERRORS)
def enable_external_logs(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return _change_log_sharing(db, project_id, current_user, True)


@router.delete(LOG_PATH, responses=LOG_OWNER_ERRORS)
def disable_external_logs(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return _change_log_sharing(db, project_id, current_user, False)


@router.post(
    "/external/{project_id}/logs",
    responses={**INGEST_ERRORS, 403: {"description": "Log sharing disabled"}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": LOG_REPORT_SCHEMA}},
        }
    },
)
def receive_external_logs(
    project_id: int,
    credentials: Credentials,
    report: Annotated[ExternalLogReport, Depends(_log_report)],
    db: Session = Depends(get_db),
):
    logs_service.receive(db, project_id, credentials.credentials, report)
    return _no_store("External log tail accepted")
