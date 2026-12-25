"""Add independent chatbot conversations and turns.

Revision ID: 0006_opsmind_foundation
Revises: 0005_gitops_operations
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0006_opsmind_foundation"
down_revision = "0005_gitops_operations"
branch_labels = None
depends_on = None


def upgrade():
    # The historical 0001 migration creates current metadata on fresh installs.
    # Guard the additive migration so both fresh installs and upgrades work.
    inspector = inspect(op.get_bind())
    if not inspector.has_table("chatbot_conversations"):
        op.create_table(
            "chatbot_conversations",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "owner_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
            ),
            sa.Column("environment", sa.String(30)),
            sa.Column(
                "file_id",
                sa.Integer(),
                sa.ForeignKey("generated_files.id", ondelete="CASCADE"),
            ),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("active_turn_id", sa.String(36)),
            sa.Column("lease_until", sa.DateTime(timezone=True)),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        op.create_index(
            "ix_chatbot_owner_updated",
            "chatbot_conversations",
            ["owner_id", "updated_at"],
        )
        op.create_index(
            "ix_chatbot_conversations_project_id",
            "chatbot_conversations",
            ["project_id"],
        )
    if not inspector.has_table("chatbot_turns"):
        op.create_table(
            "chatbot_turns",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "conversation_id",
                sa.String(36),
                sa.ForeignKey("chatbot_conversations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("client_message_id", sa.String(36), nullable=False),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("status", sa.String(24), nullable=False),
            sa.Column("response", sa.JSON()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint(
                "conversation_id", "client_message_id", name="uq_chatbot_client_message"
            ),
        )
        op.create_index(
            "ix_chatbot_turns_created",
            "chatbot_turns",
            ["conversation_id", "created_at"],
        )


def downgrade():
    op.drop_table("chatbot_turns")
    op.drop_table("chatbot_conversations")
