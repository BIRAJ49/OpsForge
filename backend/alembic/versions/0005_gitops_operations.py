"""Record GitOps action requests separately from observed Argo sync history."""

import sqlalchemy as sa
from alembic import op

revision = "0005_gitops_operations"
down_revision = "0004_project_analyzer"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("gitops_operations"):
        op.create_table(
            "gitops_operations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("status", sa.String(60), nullable=False),
            sa.Column("revision", sa.String(40)),
            sa.Column("base_revision", sa.String(40)),
            sa.Column("path", sa.String(20)),
            sa.Column("commit_sha", sa.String(40)),
            sa.Column("pull_request_url", sa.String(500)),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
        op.create_index(
            "ix_gitops_operations_project_id", "gitops_operations", ["project_id"]
        )


def downgrade():
    op.drop_index("ix_gitops_operations_project_id", table_name="gitops_operations")
    op.drop_table("gitops_operations")
