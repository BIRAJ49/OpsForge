"""Keep the readable part of a file that came with a question to OpsMind."""

from alembic import op
import sqlalchemy as sa

revision = "0014_opsmind_attachments"
down_revision = "0013_app_alerts"
branch_labels = None
depends_on = None

TABLE = "chatbot_turns"
COLUMN = "attachment"


def upgrade():
    # A fresh install already has it: revision 0001 creates the current metadata.
    columns = sa.inspect(op.get_bind()).get_columns(TABLE)
    if COLUMN not in {column["name"] for column in columns}:
        op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column(COLUMN)
