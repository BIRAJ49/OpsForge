"""Only user-owned preferences; never accepts provider secrets or platform controls."""

from typing import Annotated, Literal

from pydantic import ConfigDict, StringConstraints

from app.models.project import Environment
from app.schemas.request_input import RequestInput

Region = Literal[
    "us-east-1",
    "us-east-2",
    "us-west-1",
    "us-west-2",
    "eu-west-1",
    "eu-west-2",
    "eu-central-1",
    "eu-north-1",
    "ap-south-1",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-northeast-1",
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class WorkspacePreferences(RequestInput):
    model_config = ConfigDict(extra="forbid")

    workspace_name: Name = "My workspace"
    default_environment: Environment = Environment.dev
    default_aws_region: Region = "us-east-1"


class WorkspaceSettingsUpdate(RequestInput):
    model_config = ConfigDict(extra="forbid")

    name: Name
    preferences: WorkspacePreferences
    # Left out by pages that do not show this choice; then it stays as it is.
    email_alerts: bool | None = None
