"""Account-owner infrastructure evidence, independent of deployment execution."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, rate_limit, request_meta
from app.core.response import success_response
from app.schemas.infrastructure import AwsConnection, PlanSummary, PriceRequest
from app.services import (
    infrastructure_aws as aws,
    infrastructure_workspace as workspace,
)
from app.services.audit_service import record_audit

router = APIRouter(prefix="/infrastructure", tags=["infrastructure workspace"])
AUTH = {
    401: {"description": "Authentication required"},
    403: {"description": "Verified account required"},
}
MUTATION = {
    **AUTH,
    422: {"description": "Invalid input"},
    429: {"description": "Rate limit exceeded"},
}
OBSERVATION = {
    **MUTATION,
    409: {"description": "Connection required"},
    503: {"description": "AWS evidence unavailable"},
}


def _response(data):
    response = success_response("Infrastructure workspace", data)
    response.headers["Cache-Control"] = "no-store"
    return response


def _audit(db, user, request, action):
    ip, agent = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action=action,
        resource_type="infrastructure",
        resource_id=user.id,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()


@router.get("/aws-connection", responses=AUTH)
def get_connection(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return _response(workspace.settings_view(db, user))


@router.put(
    "/aws-connection",
    responses=MUTATION,
    dependencies=[Depends(rate_limit("infra-connect", 10, 60))],
)
def put_connection(
    payload: AwsConnection,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    workspace.save_connection(db, user, payload)
    _audit(db, user, request, "AWS read-only role saved")
    return _response(workspace.settings_view(db, user))


@router.delete("/aws-connection", responses=AUTH)
def delete_connection(
    request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    workspace.clear_connection(db, user)
    _audit(db, user, request, "AWS read-only role removed")
    return _response(workspace.settings_view(db, user))


@router.get(
    "/aws-inventory",
    responses=OBSERVATION,
    dependencies=[Depends(rate_limit("infra-inventory", 6, 60))],
)
def inventory(db: Session = Depends(get_db), user=Depends(get_current_user)):
    connection = workspace.connection(db, user)
    user_id = user.id
    db.rollback()
    return _response(aws.inventory(connection, user_id))


@router.post(
    "/aws-estimate",
    responses=OBSERVATION,
    dependencies=[Depends(rate_limit("infra-estimate", 6, 60))],
)
def estimate(
    payload: PriceRequest, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    connection = workspace.connection(db, user)
    user_id = user.id
    db.rollback()
    return _response(aws.quote(connection, user_id, payload))


@router.get("/plan-summary", responses=AUTH)
def get_plan(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return _response({"plan": workspace.plan(db, user)})


@router.put(
    "/plan-summary",
    responses=MUTATION,
    dependencies=[Depends(rate_limit("infra-plan", 10, 60))],
)
def put_plan(
    payload: PlanSummary,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    workspace.save_plan(db, user, payload)
    _audit(db, user, request, "Terraform plan summary imported")
    return _response({"plan": workspace.plan(db, user)})


@router.delete("/plan-summary", responses=AUTH)
def delete_plan(
    request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    workspace.clear_plan(db, user)
    _audit(db, user, request, "Terraform plan summary removed")
    return _response({"plan": None})
