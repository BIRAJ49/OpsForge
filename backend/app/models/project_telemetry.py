"""One bounded, independently authenticated telemetry connection per project."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProjectTelemetryConnection(Base):
    __tablename__ = "project_telemetry_connections"

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    logs_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    logs_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    log_snapshot: Mapped[dict | None] = mapped_column(JSON)
