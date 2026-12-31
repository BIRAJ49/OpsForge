"""Remember the state of each app, and who wants an email when it changes."""

from alembic import op
import sqlalchemy as sa

revision = "0013_app_alerts"
down_revision = "0012_encrypted_secrets"
branch_labels = None
depends_on = None

TABLE = "app_alerts"
CHOICE = "email_alerts"


def _time(name, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade():
    # A fresh install already has both: revision 0001 creates the current metadata.
    inspector = sa.inspect(op.get_bind())
    if CHOICE not in {column["name"] for column in inspector.get_columns("users")}:
        op.add_column(
            "users",
            sa.Column(CHOICE, sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if inspector.has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("state", sa.String(10), nullable=False),
        _time("state_since"),
        _time("live_since"),
        _time("silent_since", nullable=True),
        sa.Column("told", sa.String(10), nullable=True),
        _time("email_after", nullable=True),
    )


def downgrade():
    op.drop_table(TABLE)
    with op.batch_alter_table("users") as batch:
        batch.drop_column(CHOICE)
