from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class DeployRequest(BaseModel):
    """Without a change, reconcile the reviewed Git state; with one, propose it."""

    confirmed: bool = False
    image_tag: str | None = Field(default=None, max_length=120)
    replicas: int | None = Field(default=None, ge=1, le=50)
    workload: str | None = Field(
        default=None, pattern=r"^[a-z0-9]([-a-z0-9.]{0,61}[a-z0-9])?$"
    )

    @model_validator(mode="after")
    def one_change(self):
        if self.image_tag is not None and self.replicas is not None:
            raise ValueError("Propose one change at a time")
        if (self.replicas is None) != (self.workload is None):
            raise ValueError("Scaling needs a workload and a replica count")
        return self


class ScaleRequest(BaseModel):
    replicas: int = Field(ge=1, le=50)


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
