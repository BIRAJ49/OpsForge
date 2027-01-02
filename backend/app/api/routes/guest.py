from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import client_address, rate_limit
from app.core.response import success_response
from app.models.guest_usage import GuestUsage
from app.schemas.project import USUAL_DEPTH, Depth, Template
from app.schemas.request_input import NO_NUL, Description, RequestInput
from app.services.described_project_service import visitor_project

router = APIRouter(prefix="/guest", tags=["guest"])

GUEST_LIMIT = 3
# The browser chooses its own name, so new names from one address are counted too.
BROWSERS_OF_ONE_ADDRESS = 50
GUEST_ERRORS = {429: {"description": "The visitor has used all generations"}}
GENERATIONS = [Depends(rate_limit("guest-generate", 30, 60))]
BrowserName = Annotated[str | None, Header(max_length=100, pattern=NO_NUL)]


class VisitorProject(RequestInput):
    name: str = Field(min_length=1, max_length=120)
    description: Description = ""
    template: Template | None = None
    depth: Depth = USUAL_DEPTH


def _guest_key(request: Request, x_guest_id: str | None) -> str:
    return f"{x_guest_id or 'browser'}:{client_address(request) or 'unknown'}"


def _usage(count: int) -> dict[str, int]:
    return {
        "count": count,
        "limit": GUEST_LIMIT,
        "remaining": max(0, GUEST_LIMIT - count),
    }


def _browsers_today(db: Session, address: str | None) -> int:
    yesterday = datetime.now(UTC) - timedelta(days=1)
    return db.scalar(
        select(func.count(GuestUsage.id)).where(
            GuestUsage.ip_address == address, GuestUsage.created_at > yesterday
        )
    )


def _count_generation(db: Session, request: Request, x_guest_id: str | None) -> dict:
    key = _guest_key(request, x_guest_id)
    row = db.scalar(select(GuestUsage).where(GuestUsage.guest_key == key))
    if not row:
        address = client_address(request)
        # Not the limit of this visitor: tomorrow there is room again.
        if _browsers_today(db, address) >= BROWSERS_OF_ONE_ADDRESS:
            raise HTTPException(
                status_code=429, detail="Too many new visitors from this address"
            )
        row = GuestUsage(guest_key=key, ip_address=address, generation_count=0)
        db.add(row)
        db.flush()
    # In one step, so that requests at the same moment cannot all be the third.
    counted = db.execute(
        update(GuestUsage)
        .where(GuestUsage.id == row.id, GuestUsage.generation_count < GUEST_LIMIT)
        .values(generation_count=GuestUsage.generation_count + 1)
    )
    if not counted.rowcount:
        raise HTTPException(status_code=429, detail="Guest generation limit reached")
    db.refresh(row)
    return _usage(row.generation_count)


@router.get("/usage")
def usage(
    request: Request,
    x_guest_id: BrowserName = None,
    db: Session = Depends(get_db),
):
    key = _guest_key(request, x_guest_id)
    row = db.scalar(select(GuestUsage).where(GuestUsage.guest_key == key))
    return success_response(
        "Guest usage loaded", _usage(row.generation_count if row else 0)
    )


@router.post("/usage/increment", dependencies=GENERATIONS, responses=GUEST_ERRORS)
def increment(
    request: Request,
    x_guest_id: BrowserName = None,
    db: Session = Depends(get_db),
):
    """For pages that were open before visitors got their files from the server."""
    used = _count_generation(db, request, x_guest_id)
    db.commit()
    return success_response("Guest usage updated", used)


@router.post(
    "/generate",
    dependencies=GENERATIONS,
    responses=GUEST_ERRORS,
)
def generate(
    payload: VisitorProject,
    request: Request,
    x_guest_id: BrowserName = None,
    db: Session = Depends(get_db),
):
    """Files for a visitor. They are returned and not saved."""
    used = _count_generation(db, request, x_guest_id)
    project = visitor_project(
        payload.name, payload.description, payload.template, payload.depth
    )
    db.commit()
    return success_response("Files generated", {**project, "usage": used})
