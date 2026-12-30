from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import rate_limit
from app.core.response import success_response
from app.models.guest_usage import GuestUsage
from app.services.described_project_service import visitor_project

router = APIRouter(prefix="/guest", tags=["guest"])

GUEST_LIMIT = 3
LIMIT_REACHED = (
    "Guest generation limit reached. Login or create an account to continue."
)
GUEST_ERRORS = {429: {"description": "The visitor has used all generations"}}


class VisitorProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=8000)
    template: (
        Literal[
            "Docker",
            "Kubernetes",
            "CI/CD",
            "Terraform",
            "AWS Deployment",
            "Monitoring",
            "Self-Healing DevOps",
        ]
        | None
    ) = None
    depth: Literal["Beginner", "Intermediate", "Advanced"] = "Intermediate"


def _guest_key(request: Request, x_guest_id: str | None) -> str:
    ip = request.client.host if request.client else "unknown"
    return f"{x_guest_id or 'browser'}:{ip}"


def _usage(count: int) -> dict[str, int]:
    return {
        "count": count,
        "limit": GUEST_LIMIT,
        "remaining": max(0, GUEST_LIMIT - count),
    }


def _count_generation(db: Session, request: Request, x_guest_id: str | None) -> dict:
    key = _guest_key(request, x_guest_id)
    ip = request.client.host if request.client else None
    row = db.scalar(select(GuestUsage).where(GuestUsage.guest_key == key))
    if not row:
        row = GuestUsage(guest_key=key, ip_address=ip, generation_count=0)
        db.add(row)
        db.flush()
    if row.generation_count >= GUEST_LIMIT:
        raise HTTPException(status_code=429, detail=LIMIT_REACHED)
    row.generation_count += 1
    return _usage(row.generation_count)


@router.get("/usage")
def usage(
    request: Request,
    x_guest_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    key = _guest_key(request, x_guest_id)
    row = db.scalar(select(GuestUsage).where(GuestUsage.guest_key == key))
    return success_response(
        "Guest usage loaded", _usage(row.generation_count if row else 0)
    )


@router.post("/usage/increment", responses=GUEST_ERRORS)
def increment(
    request: Request,
    x_guest_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """For pages that were open before visitors got their files from the server."""
    used = _count_generation(db, request, x_guest_id)
    db.commit()
    return success_response("Guest usage updated", used)


@router.post(
    "/generate",
    dependencies=[Depends(rate_limit("guest-generate", 30, 60))],
    responses=GUEST_ERRORS,
)
def generate(
    payload: VisitorProject,
    request: Request,
    x_guest_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Files for a visitor. They are returned and not saved."""
    used = _count_generation(db, request, x_guest_id)
    project = visitor_project(
        payload.name, payload.description, payload.template, payload.depth
    )
    db.commit()
    return success_response("Files generated", {**project, "usage": used})
