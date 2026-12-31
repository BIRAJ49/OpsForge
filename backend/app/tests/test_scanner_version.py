"""Generated workflows use a scanner version that exists, also the ones from before."""

import importlib.util
import re
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from app.core.database import SessionLocal, engine
from app.models.generated_file import GeneratedFile
from app.services.generate_from_analysis_service import TRIVY_ACTION
from app.tests.test_chatbot_foundation import token_for

ROOT = Path(__file__).parents[3]
MIGRATION = ROOT / "backend/alembic/versions/0016_scanner_version.py"
WORKFLOW = ".github/workflows/ci-cd.yml"
REMOVED = "aquasecurity/trivy-action@0.28.0"
STEP = "      - name: Scan\n        uses: {}\n        with:\n          scan-type: fs\n"


@pytest.fixture
def migration():
    spec = importlib.util.spec_from_file_location("scanner_version", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def migrate(migration, step):
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(migration, step)()


def stored():
    with SessionLocal() as db:
        rows = db.execute(select(GeneratedFile.file_path, GeneratedFile.content))
        return {path: content for path, content in rows}


@pytest.fixture
def project(client):
    headers = token_for(client, "workflow-owner@example.com")
    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "shop",
            "app_type": "fullstack",
            "stack": "FastAPI + GitHub Actions",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    project_id = created.json()["data"]["id"]
    client.post(f"/api/projects/{project_id}/generate", headers=headers)
    return project_id


def test_a_new_workflow_uses_a_fixed_version(project):
    [used] = re.findall(r"uses: (aquasecurity/\S+) # v[\d.]+\n", stored()[WORKFLOW])
    assert re.fullmatch(r"aquasecurity/trivy-action@[0-9a-f]{40}", used)


def test_opsforge_and_the_generated_workflow_use_the_same_version():
    own = (ROOT / ".github/workflows/build.yml").read_text()
    assert f"uses: {TRIVY_ACTION}\n" in own


def test_workflows_from_before_are_corrected(project, migration):
    before = STEP.format(REMOVED)
    with SessionLocal() as db:
        for file in db.scalars(select(GeneratedFile)):
            if file.file_path in {WORKFLOW, "README.md"}:
                file.content = before
        db.commit()
    others = {path: text for path, text in stored().items() if path != WORKFLOW}

    migrate(migration, "upgrade")
    corrected = stored()
    assert corrected.pop(WORKFLOW) == STEP.format(TRIVY_ACTION)
    assert corrected == others

    migrate(migration, "upgrade")
    migrate(migration, "downgrade")
    assert stored()[WORKFLOW] == STEP.format(TRIVY_ACTION)
