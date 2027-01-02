"""Versioned numeric-only external workload observation contract."""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing_extensions import Self


class ExternalTelemetry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    pod_count: int = Field(ge=0, le=100_000)
    ready_pods: int = Field(ge=0, le=100_000)
    # How many Deployments and the like there are, and how many have a ready pod.
    workload_count: int | None = Field(default=None, ge=0, le=100_000)
    ready_workloads: int | None = Field(default=None, ge=0, le=100_000)
    container_restarts: int = Field(ge=0, le=1_000_000_000)
    cpu_cores: float | None = Field(default=None, ge=0, le=100_000)
    memory_mib: float | None = Field(default=None, ge=0, le=1_000_000_000)
    requests_per_minute: float | None = Field(default=None, ge=0, le=1_000_000_000)
    error_rate_percent: float | None = Field(default=None, ge=0, le=100)
    p95_latency_ms: float | None = Field(default=None, ge=0, le=3_600_000)

    @model_validator(mode="after")
    def readiness_counts(self) -> Self:
        if self.ready_pods > self.pod_count:
            raise ValueError("Ready pods exceed the observed pod count")
        if (self.ready_workloads or 0) > (self.workload_count or 0):
            raise ValueError("Ready workloads exceed the observed workload count")
        return self

    @model_validator(mode="after")
    def http_observations(self) -> Self:
        if self.error_rate_percent is not None and not self.requests_per_minute:
            raise ValueError(
                "Error percentage requires observed positive request traffic"
            )
        if self.p95_latency_ms is not None and self.requests_per_minute == 0:
            raise ValueError(
                "Idle request traffic cannot have measured request latency"
            )
        return self
