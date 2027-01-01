"""Show the stack that was found in a repository, and no longer the default one."""

from alembic import op
import sqlalchemy as sa

revision = "0018_detected_stack"
down_revision = "0017_project_file_choice"
branch_labels = None
depends_on = None

# Every upload and import got this one, whatever was in it.
DEFAULT = "React + FastAPI + PostgreSQL + Redis"
LENGTH = 255

projects = sa.table(
    "projects", sa.column("id", sa.Integer), sa.column("stack", sa.String)
)
analyses = sa.table(
    "project_analyses",
    sa.column("id", sa.Integer),
    sa.column("project_id", sa.Integer),
    sa.column("detected_stack", sa.JSON),
)


def upgrade():
    connection = op.get_bind()
    found = connection.execute(
        sa.select(analyses.c.project_id, analyses.c.detected_stack)
        .join(projects, projects.c.id == analyses.c.project_id)
        .where(projects.c.stack == DEFAULT)
        .order_by(analyses.c.id)
    ).all()
    for project_id, names in found:
        connection.execute(
            sa.update(projects)
            .where(projects.c.id == project_id)
            .values(stack=" + ".join(names)[:LENGTH] if names else DEFAULT)
        )


def downgrade():
    """The right names also fit the version from before."""
