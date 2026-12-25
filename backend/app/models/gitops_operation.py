from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class GitOpsOperation(Base):
    """An action request, not a claim that the cluster deployed successfully."""

    __tablename__ = "gitops_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(60), nullable=False)
    revision: Mapped[str | None] = mapped_column(String(40))
    base_revision: Mapped[str | None] = mapped_column(String(40))
    path: Mapped[str | None] = mapped_column(String(20))
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    pull_request_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
