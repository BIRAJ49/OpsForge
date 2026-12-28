"""Encrypt the integration secrets that earlier releases stored as readable text."""

from alembic import op
import sqlalchemy as sa

from app.core.encryption import PREFIX, decrypt, encrypt

revision = "0012_encrypted_secrets"
down_revision = "0011_deployment_proposals"
branch_labels = None
depends_on = None

# Plain columns: the model would already encrypt and decrypt.
integrations = sa.table(
    "integrations", sa.column("id", sa.Integer), sa.column("secret_value", sa.Text)
)


def _rewrite(rows, convert):
    connection = op.get_bind()
    # Lock the rows, so a token that is saved meanwhile is not overwritten.
    selected = connection.execute(
        sa.select(integrations).where(rows).with_for_update()
    ).all()
    for row in selected:
        connection.execute(
            sa.update(integrations)
            .where(integrations.c.id == row.id)
            .values(secret_value=convert(row.secret_value))
        )


def upgrade():
    _rewrite(integrations.c.secret_value.not_like(f"{PREFIX}%"), encrypt)


def downgrade():
    _rewrite(integrations.c.secret_value.like(f"{PREFIX}%"), decrypt)
