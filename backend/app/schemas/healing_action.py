from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.schemas.deployment import PodName, Replicas, ReviewedRollback, Revision
from app.schemas.deployment import WorkloadName
from app.schemas.incident import IncidentDetails
from app.schemas.request_input import LongText, RequestInput

RESTART = "restart deployment"
SCALE = "scale deployment"
ROLLBACK = "rollback deployment"
COLLECT_LOGS = "collect logs"
CREATE_INCIDENT = "create incident"
RESOLVE_INCIDENT = "mark resolved"


class RestartParameters(RequestInput):
    """A pod may be named instead of its Deployment, together with what was seen."""

    workload: WorkloadName | None = None
    pod_name: PodName | None = None
    namespace: str | None = Field(default=None, max_length=253)
    status: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def has_target(self):
        if self.workload is None and self.pod_name is None:
            raise ValueError("Choose a deployment or one of its pods")
        return self


class ScaleParameters(BaseModel):
    workload: WorkloadName
    replicas: Replicas
    expected_head: Revision


class LogParameters(BaseModel):
    pod_name: PodName


class NoParameters(BaseModel):
    """The linked incident is the target."""


PARAMETERS = {
    RESTART: RestartParameters,
    SCALE: ScaleParameters,
    ROLLBACK: ReviewedRollback,
    COLLECT_LOGS: LogParameters,
    CREATE_INCIDENT: IncidentDetails,
    RESOLVE_INCIDENT: NoParameters,
}


def check_parameters(action_type: str, parameters: dict | None) -> dict:
    schema = PARAMETERS[action_type]
    return schema.model_validate(parameters or {}).model_dump(exclude_none=True)


class HealingAnalyzeRequest(RequestInput):
    project_id: int | None = None
    deployment_id: int | None = None
    incident_id: int | None = None
    signal: LongText


class HealingActionRequest(RequestInput):
    project_id: int | None = None
    deployment_id: int | None = None
    incident_id: int | None = None
    action_type: str = Field(pattern=f"^({'|'.join(PARAMETERS)})$")
    parameters: dict | None = None

    @model_validator(mode="after")
    def is_complete(self):
        """Refuse an unusable request now, not after somebody approved it."""
        self.parameters = check_parameters(self.action_type, self.parameters)
        if self.action_type == RESOLVE_INCIDENT and self.incident_id is None:
            raise ValueError("Choose the incident to resolve")
        return self


class HealingActionOut(BaseModel):
    id: int
    project_id: int | None
    project_name: str | None = None
    deployment_id: int | None
    incident_id: int | None
    action_type: str
    status: str
    requires_admin_approval: bool = False
    requested_by: int | None
    approved_by: int | None
    parameters: dict | None
    result: dict | None
    created_at: datetime
    approved_at: datetime | None
    executed_at: datetime | None

    model_config = {"from_attributes": True}
