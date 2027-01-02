"""Version-one advisory chatbot contracts."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.request_input import RequestInput

MAX_ATTACHMENT_CHARS = 200 * 1024

ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
AnswerText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)
]


class ConversationCreate(RequestInput):
    model_config = ConfigDict(extra="forbid")
    project_id: int | None = Field(default=None, gt=0)
    file_id: int | None = Field(default=None, gt=0)
    title: ShortText = "New conversation"


class ContextRequest(RequestInput):
    model_config = ConfigDict(extra="forbid")
    source: Literal[
        "configuration",
        "ci",
        "deployments",
        "gitops",
        "kubernetes",
        "monitoring",
        "diagnosis",
        "logs",
        "incidents",
        "security",
    ] = "configuration"
    record_id: int | None = Field(default=None, gt=0)
    lookback_minutes: Literal[15, 30, 60] = 30

    @model_validator(mode="after")
    def validate_record(self):
        if self.record_id is not None and self.source not in {
            "ci",
            "deployments",
            "incidents",
            "diagnosis",
            "security",
        }:
            raise ValueError("This source does not support a record ID")
        return self


class MessageAttachment(BaseModel):
    """A text file, already decoded by the browser."""

    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    content: Annotated[str, StringConstraints(max_length=MAX_ATTACHMENT_CHARS)]


class MessageCreate(RequestInput):
    model_config = ConfigDict(extra="forbid")
    client_message_id: UUID
    message: QuestionText
    context: ContextRequest = Field(default_factory=ContextRequest)
    attachment: MessageAttachment | None = None


class RepairSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: ShortText
    guidance: Annotated[str, StringConstraints(min_length=1, max_length=1800)]
    evidence_ids: list[str] = Field(min_length=1, max_length=4)


class ModelAnswer(BaseModel):
    """Only these model fields are accepted; the server supplies status and evidence."""

    model_config = ConfigDict(extra="forbid")
    answer: AnswerText
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    repair_suggestions: list[RepairSuggestion] = Field(
        default_factory=list, max_length=3
    )
    missing_evidence: list[Annotated[str, StringConstraints(max_length=240)]] = Field(
        default_factory=list, max_length=8
    )
