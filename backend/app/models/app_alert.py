"""What OpsForge last saw of an app, and what its owner was told about it."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AppAlert(Base):
    __tablename__ = "app_alerts"

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(10), nullable=False)
    state_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # Since when news of this app has come regularly, and since when it is missing.
    live_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    silent_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The problem the owner knows about. Empty when they think that all is well.
    told: Mapped[str | None] = mapped_column(String(10))
    email_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
