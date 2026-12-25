from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user
from app.core.response import success_response
from app.services.project_evidence_service import project_evidence

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/projects/{project_id}/evidence")
async def evidence(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "Project investigation evidence loaded", await project_evidence(db, project)
    )
