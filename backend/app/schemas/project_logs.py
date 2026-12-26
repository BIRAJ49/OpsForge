from pydantic import BaseModel, ConfigDict, Field


class PodLogQuery(BaseModel):
    """Only the selected pod/container and bounded tail controls are accepted."""

    model_config = ConfigDict(extra="forbid")

    pod: str = Field(
        min_length=1,
        max_length=253,
        pattern=r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$",
    )
    container: str = Field(
        min_length=1, max_length=63, pattern=r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$"
    )
    previous: bool = False
    minutes: int = Field(default=15, ge=1, le=60)
    limit: int = Field(default=200, ge=1, le=500)
