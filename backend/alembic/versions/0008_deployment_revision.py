"""Track the exact Git revision requested for a rollout."""

from alembic import op
import sqlalchemy as sa

revision = "0008_deployment_revision"
down_revision = "0007_opsmind_context"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("deployments")
    if not any(column["name"] == "git_revision" for column in columns):
        op.add_column(
            "deployments", sa.Column("git_revision", sa.String(40), nullable=True)
        )


def downgrade():
    with op.batch_alter_table("deployments") as batch:
        batch.drop_column("git_revision")
