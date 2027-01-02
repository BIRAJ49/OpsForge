"""Know which tokens belong to one login, so that a copied token can end it."""

from alembic import op
import sqlalchemy as sa

revision = "0020_login_families"
down_revision = "0019_longer_columns"
branch_labels = None
depends_on = None

TABLE = "refresh_tokens"
INDEX = "ix_refresh_tokens_family"
COLUMNS = {
    "family": sa.String(36),
    "login_at": sa.DateTime(timezone=True),
    "used_at": sa.DateTime(timezone=True),
}


def _existing() -> set[str]:
    columns = sa.inspect(op.get_bind()).get_columns(TABLE)
    return COLUMNS.keys() & {column["name"] for column in columns}


def upgrade():
    # A fresh install already has them: revision 0001 creates the current metadata.
    missing = COLUMNS.keys() - _existing()
    for name in missing:
        op.add_column(TABLE, sa.Column(name, COLUMNS[name]))
    if "family" in missing:
        op.create_index(INDEX, TABLE, ["family"])


def downgrade():
    op.drop_index(INDEX, TABLE)
    with op.batch_alter_table(TABLE) as batch:
        for name in COLUMNS:
            batch.drop_column(name)
