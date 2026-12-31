"""Keep which files a person chose for a project that was described."""

from alembic import op
import sqlalchemy as sa

revision = "0017_project_file_choice"
down_revision = "0016_scanner_version"
branch_labels = None
depends_on = None

TABLE = "projects"
COLUMNS = {"template": 40, "depth": 20}


def upgrade():
    # A fresh install already has them: revision 0001 creates the current metadata.
    # Empty means every file, which is what the projects from before have.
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
