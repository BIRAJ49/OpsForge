"""Opt-in bounded external log tail fields on the existing telemetry connection."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0009_external_project_logs"
down_revision = "0008_project_telemetry"
branch_labels = None
depends_on = None

TABLE = "project_telemetry_connections"


def upgrade():
    # Revision 0001 creates the latest model metadata on fresh installs.
    existing = {column["name"] for column in inspect(op.get_bind()).get_columns(TABLE)}
    for column in (
        sa.Column(
            "logs_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("logs_received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("log_snapshot", sa.JSON(), nullable=True),
    ):
        if column.name not in existing:
            op.add_column(TABLE, column)


def downgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("log_snapshot")
        batch.drop_column("logs_received_at")
        batch.drop_column("logs_enabled")
