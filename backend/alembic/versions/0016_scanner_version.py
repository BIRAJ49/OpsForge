"""Correct the scanner version in workflows that were generated before."""

from alembic import op
import sqlalchemy as sa

revision = "0016_scanner_version"
down_revision = "0015_code_attempts"
branch_labels = None
depends_on = None

# This version was removed from GitHub, so every run of these workflows fails.
REMOVED = "aquasecurity/trivy-action@0.28.0"
CURRENT = "aquasecurity/trivy-action@ed142fd0673e97e23eac54620cfb913e5ce36c25 # v0.36.0"
FILES = sa.table(
    "generated_files", sa.column("file_path", sa.String), sa.column("content", sa.Text)
)


def upgrade():
    op.execute(
        FILES.update()
        .where(FILES.c.file_path == ".github/workflows/ci-cd.yml")
        .where(FILES.c.content.contains(REMOVED))
        .values(content=sa.func.replace(FILES.c.content, REMOVED, CURRENT))
    )


def downgrade():
    # The older version of OpsForge works with the corrected files as well.
    pass
