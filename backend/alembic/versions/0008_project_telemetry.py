"""Store the latest external telemetry snapshot and a scoped token digest."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0008_project_telemetry"
down_revision = "0007_opsmind_context"
branch_labels = None
depends_on = None


def upgrade():
    # Revision 0001 creates the current model metadata on fresh installs.
    if inspect(op.get_bind()).has_table("project_telemetry_connections"):
        return
    op.create_table(
        "project_telemetry_connections",
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=True),
    )


def downgrade():
    op.drop_table("project_telemetry_connections")
