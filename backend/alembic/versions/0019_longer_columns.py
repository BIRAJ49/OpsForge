"""Make room for every branch name of GitHub and every email address."""

from alembic import op
import sqlalchemy as sa

revision = "0019_longer_columns"
down_revision = "0018_detected_stack"
branch_labels = None
depends_on = None

BEFORE = 120
# The table, the column and its new length.
COLUMNS = (
    ("uploaded_projects", "branch_name", 255),
    ("audit_logs", "resource_id", 320),
)


def upgrade():
    # A fresh install already has them: revision 0001 creates the current metadata.
    for table, column, length in COLUMNS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column,
                existing_type=sa.String(BEFORE),
                type_=sa.String(length),
                existing_nullable=True,
            )


def downgrade():
    """The longer columns also fit the version from before, and keep every value."""
