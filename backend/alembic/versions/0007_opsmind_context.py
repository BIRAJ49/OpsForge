"""Retain the safe, typed context request for idempotent operational turns."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0007_opsmind_context"
down_revision = "0006_opsmind_foundation"
branch_labels = None
depends_on = None


def upgrade():
    columns = inspect(op.get_bind()).get_columns("chatbot_turns")
    if not any(column["name"] == "context_request" for column in columns):
        op.add_column(
            "chatbot_turns", sa.Column("context_request", sa.JSON(), nullable=True)
        )


def downgrade():
    with op.batch_alter_table("chatbot_turns") as batch:
        batch.drop_column("context_request")
