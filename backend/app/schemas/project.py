from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.models.project import AppType, DeploymentType, Environment
from app.schemas.request_input import (
    Address,
    BranchName,
    Description,
    FilePaths,
    RequestInput,
    ShortText,
)

Template = Literal[
    "Docker",
    "Kubernetes",
    "CI/CD",
    "Terraform",
    "AWS Deployment",
    "Monitoring",
    "Self-Healing DevOps",
]
Depth = Literal["Beginner", "Intermediate", "Advanced"]
USUAL_DEPTH: Depth = "Intermediate"


class ProjectCreate(RequestInput):
    name: str = Field(min_length=2, max_length=120)
    description: Description | None = None
    app_type: AppType
    stack: ShortText = "React + FastAPI + PostgreSQL + Redis"
    deployment_type: DeploymentType
    environment: Environment
    monitoring_enabled: bool = True
    security_scan_enabled: bool = True
    ai_assistant_enabled: bool = True
    auto_healing_enabled: bool = False
    template: Template | None = None
    depth: Depth | None = None

    @model_validator(mode="after")
    def template_has_a_depth(self) -> Self:
        if self.template and not self.depth:
            self.depth = USUAL_DEPTH
        return self


class ProjectUpdate(RequestInput):
    """What is left out stays the same. Only the description can be emptied."""

    name: str = Field(default=None, min_length=2, max_length=120)
    description: Description | None = None
    app_type: AppType = Field(default=None)
    stack: ShortText = Field(default=None)
    deployment_type: DeploymentType = Field(default=None)
    environment: Environment = Field(default=None)
    monitoring_enabled: bool = Field(default=None)
    security_scan_enabled: bool = Field(default=None)
    ai_assistant_enabled: bool = Field(default=None)
    auto_healing_enabled: bool = Field(default=None)


class GitHubPushRequest(RequestInput):
    github_repo_url: Address | None = None
    branch_name: BranchName | None = None
    new_branch_name: BranchName | None = None
    # The files of the branch that the person agreed to replace.
    replace_files: FilePaths = []


class ProjectSummary(BaseModel):
    """A project in the lists of an administrator, without its text."""

    id: int
    name: str
    app_type: AppType
    stack: str
    deployment_type: DeploymentType
    environment: Environment
    monitoring_enabled: bool
    security_scan_enabled: bool
    ai_assistant_enabled: bool
    auto_healing_enabled: bool
    github_repo_url: str | None
    gitops_repo_url: str | None
    registry_image: str | None
    namespace: str
    owner_id: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProjectOut(ProjectSummary):
    description: str | None
