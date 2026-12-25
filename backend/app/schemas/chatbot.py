"""Version-one advisory chatbot contracts."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
AnswerText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)
]


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: int | None = Field(default=None, gt=0)
    file_id: int | None = Field(default=None, gt=0)
    title: ShortText = "New conversation"


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: UUID
    message: QuestionText


class ModelAnswer(BaseModel):
    """Only these model fields are accepted; the server supplies status and evidence."""

    model_config = ConfigDict(extra="forbid")
    answer: AnswerText
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)
    missing_evidence: list[Annotated[str, StringConstraints(max_length=240)]] = Field(
        default_factory=list, max_length=8
    )
