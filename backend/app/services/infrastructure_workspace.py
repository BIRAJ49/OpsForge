"""User-scoped AWS connection metadata and sanitized imported plan summaries."""

from datetime import UTC, datetime
from typing import get_args

from sqlalchemy import select

from app.core.config import settings
from app.models.user import User
from app.schemas.infrastructure import AwsConnection, PlanSummary, Region
from app.services import infrastructure_aws as aws
from app.services.integration_service import (
    delete_user_integration,
    get_user_config_value,
    get_user_status,
    upsert_user_integration,
)

AWS_PROVIDER = "aws-infrastructure"
PLAN_PROVIDER = "terraform-plan-summary"


def _lock(db, user):
    db.execute(select(User.id).where(User.id == user.id).with_for_update()).scalar_one()


def connection(db, user):
    status = get_user_status(db, AWS_PROVIDER, user)
    return (
        AwsConnection.model_validate(status["config"])
        if status["status"] == "configured"
        else None
    )


def settings_view(db, user):
    current = connection(db, user)
    region = (
        get_user_config_value(db, "workspace-preferences", user, "default_aws_region")
        or "us-east-1"
    )
    return {
        "enabled": settings.INFRASTRUCTURE_AWS_ENABLED,
        "external_id": aws.external_id(user.id),
        "connection": current.model_dump() if current else None,
        "default_region": region if region in get_args(Region) else "us-east-1",
    }


def save_connection(db, user, payload):
    _lock(db, user)
    upsert_user_integration(db, AWS_PROVIDER, None, payload.model_dump(), user)


def clear_connection(db, user):
    _lock(db, user)
    delete_user_integration(db, AWS_PROVIDER, user)


def plan(db, user):
    status = get_user_status(db, PLAN_PROVIDER, user)
    return status["config"] if status["status"] == "configured" else None


def save_plan(db, user, payload: PlanSummary):
    _lock(db, user)
    upsert_user_integration(
        db,
        PLAN_PROVIDER,
        None,
        {"summary": payload.model_dump(), "received_at": datetime.now(UTC).isoformat()},
        user,
    )


def clear_plan(db, user):
    _lock(db, user)
    delete_user_integration(db, PLAN_PROVIDER, user)
