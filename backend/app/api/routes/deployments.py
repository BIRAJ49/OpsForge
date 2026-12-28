from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.deployment import Deployment
from app.schemas.deployment import DeployRequest, DeploymentOut, ScaleRequest
from app.services.audit_service import record_audit
from app.services import argocd_service
from app.services.deployment_service import deploy, observe_rollout, start_rollout

router = APIRouter(tags=["deployments"])
NOT_FOUND = "Deployment not found"


def _owned(db, deployment_id, user):
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(404, NOT_FOUND)
    project = project_for_user(deployment.project_id, db, user)
    return deployment, project


def _serialize(deployment):
    return DeploymentOut.model_validate(deployment).model_dump()


@router.post(
    "/projects/{project_id}/deploy",
    responses={409: {"description": "GitOps deployment prerequisites not satisfied"}},
)
async def deploy_project(
    project_id: int,
    payload: DeployRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if (
        not payload.confirmed
        or payload.image_tag is not None
        or payload.replicas is not None
    ):
        raise HTTPException(
            409,
            "Confirm reconciliation of the reviewed Git state; image and replicas are managed in Git",
        )
    deployment = await deploy(db, project, current_user)
    ip, ua = request_meta(request)
    audit = record_audit(
        db,
        user_id=current_user.id,
        action="Deployment trigger",
        resource_type="deployment",
        resource_id=deployment.id,
        ip_address=ip,
        user_agent=ua,
        status="requested",
    )
    db.commit()
    try:
        await start_rollout(project, deployment)
    finally:
        audit.status = deployment.status
        db.commit()
    return success_response(
        "GitOps rollout requested; health not yet verified", _serialize(deployment), 201
    )


@router.get("/projects/{project_id}/deployments")
def project_deployments(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    deployments = db.scalars(
        select(Deployment)
        .where(Deployment.project_id == project_id)
        .order_by(Deployment.created_at.desc())
    ).all()
    return success_response(
        "Deployments loaded", [_serialize(item) for item in deployments]
    )


@router.get("/deployments/{deployment_id}")
def get_deployment(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    deployment, _ = _owned(db, deployment_id, current_user)
    return success_response("Deployment loaded", _serialize(deployment))


@router.post(
    "/deployments/{deployment_id}/refresh", responses={404: {"description": NOT_FOUND}}
)
async def refresh(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    deployment, project = _owned(db, deployment_id, current_user)
    if (
        deployment.git_revision
        and deployment.namespace == project.namespace
        and deployment.environment == project.environment.value
    ):
        observe_rollout(deployment, await argocd_service.status(project))
        db.commit()
    return success_response("Deployment status checked", _serialize(deployment))


def _redirect_to_controlled_action(db, deployment_id, user):
    _owned(db, deployment_id, user)
    raise HTTPException(409, "Use Healing Actions or a reviewed GitOps proposal")


@router.post(
    "/deployments/{deployment_id}/restart",
    responses={409: {"description": "Use controlled remediation"}},
)
def restart(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _redirect_to_controlled_action(db, deployment_id, current_user)


@router.post(
    "/deployments/{deployment_id}/rollback",
    responses={409: {"description": "Use controlled remediation"}},
)
def rollback(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _redirect_to_controlled_action(db, deployment_id, current_user)


@router.post(
    "/deployments/{deployment_id}/scale",
    responses={409: {"description": "Use controlled remediation"}},
)
def scale(
    deployment_id: int,
    payload: ScaleRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _redirect_to_controlled_action(db, deployment_id, current_user)
