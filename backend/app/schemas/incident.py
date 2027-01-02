from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field

from app.schemas.request_input import LongText, RequestInput


SEVERITY = "^(low|medium|high|critical)$"
# It is in every list of incidents.
RootCause = Annotated[str, Field(max_length=2_000)]


class IncidentDetails(RequestInput):
    title: str = Field(min_length=3, max_length=255)
    severity: str = Field(pattern=SEVERITY)
    affected_service: str = Field(min_length=1, max_length=160)
    root_cause_summary: RootCause | None = None
    evidence: LongText | None = None


class IncidentCreate(IncidentDetails):
    project_id: int
    source: str = Field(default="manual", pattern="^(kubernetes|manual|security|mock)$")


class IncidentUpdate(RequestInput):
    """What is left out stays the same. Only the last two can be emptied."""

    title: str = Field(default=None, min_length=3, max_length=255)
    severity: str = Field(default=None, pattern=SEVERITY)
    affected_service: str = Field(default=None, min_length=1, max_length=160)
    status: str = Field(default=None, pattern="^(open|investigating|resolved)$")
    root_cause_summary: RootCause | None = None
    evidence: LongText | None = None


class IncidentOut(BaseModel):
    id: int
    project_id: int
    title: str
    severity: str
    affected_service: str
    status: str
    root_cause_summary: str | None
    source: str
    ai_analysis: dict | None = None
    created_at: datetime
    resolved_at: datetime | None
    resolved_by: int | None

    model_config = {"from_attributes": True}
