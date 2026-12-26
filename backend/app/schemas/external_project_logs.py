"""Bounded log tail from an explicitly authorized self-reported source."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ExternalLogLine(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    timestamp: AwareDatetime
    message: str = Field(max_length=1000)


class ExternalLogReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    pod: str = Field(
        min_length=1, max_length=253, pattern=r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$"
    )
    container: str = Field(
        min_length=1, max_length=63, pattern=r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$"
    )
    previous: bool = False
    truncated: bool = False
    rows: list[ExternalLogLine] = Field(max_length=50)
