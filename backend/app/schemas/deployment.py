from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from app.schemas.request_input import RequestInput

WorkloadName = Annotated[str, Field(pattern=r"^[a-z0-9]([-a-z0-9.]{0,61}[a-z0-9])?$")]
PodName = Annotated[
    str, Field(max_length=253, pattern=r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
Replicas = Annotated[int, Field(ge=1, le=50)]


class DeployRequest(RequestInput):
    """Without a change, reconcile the reviewed Git state; with one, propose it."""

    confirmed: bool = False
    image_tag: str | None = Field(default=None, max_length=120)
    replicas: Replicas | None = None
    workload: WorkloadName | None = None

    @model_validator(mode="after")
    def one_change(self):
        if self.image_tag is not None and self.replicas is not None:
            raise ValueError("Propose one change at a time")
        if (self.replicas is None) != (self.workload is None):
            raise ValueError("Scaling needs a workload and a replica count")
        return self


class ScaleRequest(RequestInput):
    replicas: Replicas


class ReviewedRollback(RequestInput):
    """The version to restore and the exact Git state it was previewed against."""

    revision: Revision
    expected_head: Revision
    expected_path: str = Field(pattern=r"^(k8s|helm)$")
    expected_repo: str = Field(min_length=1, max_length=500)
    expected_branch: str = Field(min_length=1, max_length=255)


class DeploymentOut(BaseModel):
    id: int
    project_id: int
    environment: str
    namespace: str
    image_name: str
    image_tag: str
    git_revision: str | None = None
    change_summary: str | None = None
    pull_request_url: str | None = None
    status: str
    replicas: int
    deployed_by: int | None
    deployed_at: datetime | None
    previous_image_tag: str | None
    rollback_available: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
