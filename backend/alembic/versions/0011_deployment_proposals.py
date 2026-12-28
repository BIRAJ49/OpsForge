"""Keep the reviewed change and its pull request with each deployment."""

from alembic import op
import sqlalchemy as sa

revision = "0011_deployment_proposals"
down_revision = "0010_deployment_revision"
branch_labels = None
depends_on = None

TABLE = "deployments"
COLUMNS = {"change_summary": 255, "pull_request_url": 500}


def upgrade():
    # A fresh install already has these columns: revision 0001 creates current metadata.
    existing = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns(TABLE)
    }
    for name, length in COLUMNS.items():
        if name not in existing:
            op.add_column(TABLE, sa.Column(name, sa.String(length), nullable=True))


def downgrade():
    with op.batch_alter_table(TABLE) as batch:
        for name in COLUMNS:
            batch.drop_column(name)
