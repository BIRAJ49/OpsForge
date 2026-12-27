"""Bounded infrastructure review contracts; no credentials, commands or plan values."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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
RoleArn = Annotated[
    str,
    StringConstraints(
        pattern=r"^arn:aws:iam::[0-9]{12}:role/OpsForgeReadOnly(?:-[A-Za-z0-9_+=,.@-]{1,44})?$",
        max_length=110,
    ),
]
ResourceType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,89}$")]


class AwsConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_arn: RoleArn
    region: Region


class PriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instance_type: Annotated[
        str, StringConstraints(pattern=r"^[a-z0-9]{1,20}\.[a-z0-9]{1,20}$")
    ]
    instance_count: int = Field(ge=1, le=100)
    hours: int = Field(ge=1, le=744)
    gp3_gib: int = Field(ge=0, le=100_000)


class PlanChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_type: ResourceType
    action: Literal["create", "update", "delete", "replace", "no-op", "read"]
    count: int = Field(ge=1, le=1000)


class PlanSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format_version: Annotated[str, StringConstraints(pattern=r"^1\.[0-9]{1,3}$")]
    terraform_version: Annotated[
        str,
        StringConstraints(
            pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?$", max_length=50
        ),
    ]
    changes: list[PlanChange] = Field(max_length=200)

    @model_validator(mode="after")
    def bounded_changes(self):
        keys = {(item.resource_type, item.action) for item in self.changes}
        if (
            len(keys) != len(self.changes)
            or sum(item.count for item in self.changes) > 1000
        ):
            raise ValueError("Invalid plan summary")
        return self
