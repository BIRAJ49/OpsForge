"""Versioned numeric-only external workload observation contract."""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing_extensions import Self


class ExternalTelemetry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    pod_count: int = Field(ge=0, le=100_000)
    ready_pods: int = Field(ge=0, le=100_000)
    container_restarts: int = Field(ge=0, le=1_000_000_000)
    cpu_cores: float | None = Field(default=None, ge=0, le=100_000)
    memory_mib: float | None = Field(default=None, ge=0, le=1_000_000_000)

    @model_validator(mode="after")
    def readiness_counts(self) -> Self:
        if self.ready_pods > self.pod_count:
            raise ValueError("Ready pods exceed the observed pod count")
        return self
