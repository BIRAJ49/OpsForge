from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.deployment import Deployment
from app.schemas.deployment import DeployRequest, DeploymentOut, ScaleRequest
from app.services import deployment_service, gitops_proposal_service
from app.services.audit_service import record_audit
from app.services.deployment_service import deploy, start_rollout
from app.services.generate_from_analysis_service import image_repositories
from app.services.gitops_operation_service import finish_operation, start_operation
from app.services.integration_service import get_user_config_value, get_user_secret

router = APIRouter(tags=["deployments"])
NOT_FOUND = "Deployment not found"
CHANGE_ERRORS = {
    400: {"description": "Invalid image tag or replica count"},
    404: {"description": "Project, deployment or generated manifests not found"},
    409: {"description": "GitOps or GitHub prerequisites not satisfied"},
    502: {"description": "GitHub or Argo CD did not confirm the request"},
}


def _owned(db, deployment_id, user):
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(404, NOT_FOUND)
    project = project_for_user(deployment.project_id, db, user)
    return deployment, project


def _serialize(deployment):
    return DeploymentOut.model_validate(deployment).model_dump()


async def _propose(db, project, user, request, payload):
    """Offer an image or replica change as a pull request in the linked repository."""
    token = get_user_secret(db, "github", user)
    if payload.replicas is not None:
        kind = "scale proposal"
        change = gitops_proposal_service.propose_scale(
            project, token, workload=payload.workload, replicas=payload.replicas
        )
    else:
        kind = "image proposal"
        login = get_user_config_value(db, "github", user, "login")
        change = gitops_proposal_service.propose_image(
            project,
            token,
            repositories=image_repositories(project, login),
            image_tag=payload.image_tag,
        )
    operation, audit = start_operation(db, project, user, request, kind)
    proposal = await finish_operation(db, operation, audit, change)
    deployment = deployment_service.record_proposal(
        db,
        project,
        user,
        proposal,
        image_tag=payload.image_tag,
        replicas=payload.replicas,
    )
    db.commit()
    return success_response(
        "Pull request created; merge it in GitHub to deploy",
        _serialize(deployment),
        201,
    )


@router.post("/projects/{project_id}/deploy", responses=CHANGE_ERRORS)
async def deploy_project(
    project_id: int,
    payload: DeployRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not payload.confirmed:
        raise HTTPException(409, "Confirm the deployment of reviewed Git state")
    if payload.image_tag is not None or payload.replicas is not None:
        return await _propose(db, project, current_user, request, payload)
    release_connection(db)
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
    release_connection(db)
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
        .order_by(Deployment.created_at.desc(), Deployment.id.desc())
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


@router.post("/deployments/{deployment_id}/refresh", responses=CHANGE_ERRORS)
async def refresh(
    deployment_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    deployment, project = _owned(db, deployment_id, current_user)
    if (
        deployment.namespace == project.namespace
        and deployment.environment == project.environment.value
    ):
        token = get_user_secret(db, "github", current_user)
        release_connection(db)
        await deployment_service.refresh(project, deployment, token)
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
