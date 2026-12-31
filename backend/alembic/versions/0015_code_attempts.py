"""Count how often an emailed code was tried."""

from alembic import op
import sqlalchemy as sa

revision = "0015_code_attempts"
down_revision = "0014_opsmind_attachments"
branch_labels = None
depends_on = None

TABLES = ("email_tokens", "password_reset_tokens")
COLUMN = "attempts"


def upgrade():
    # A fresh install already has it: revision 0001 creates the current metadata.
    inspector = sa.inspect(op.get_bind())
    for table in TABLES:
        if COLUMN not in {column["name"] for column in inspector.get_columns(table)}:
            op.add_column(
                table,
                sa.Column(COLUMN, sa.Integer(), server_default="0", nullable=False),
            )


def downgrade():
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_column(COLUMN)
