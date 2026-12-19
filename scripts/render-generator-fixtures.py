#!/usr/bin/env python3
"""Render OpsForge's generated DevOps files for every sample project in the fixtures folder.

Each fixture is copied to OUTPUT/<name>, analyzed with the same code the API runs on an
upload, and the generated files are written next to the source so Docker builds work.
Validate the result with scripts/validate-generated-files.sh OUTPUT.
"""

import argparse
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
FIXTURES = REPOSITORY / "backend/app/tests/fixtures/generator"
GITHUB_OWNER = "opsforge-fixtures"


def _configure_environment(database: Path) -> None:
    # Settings are read on import; AI stays off so the output is the deterministic template.
    os.environ.update(
        {
            "APP_ENV": "test",
            "DATABASE_URL": f"sqlite:///{database}",
            "AI_ENABLED": "false",
            "JWT_SECRET_KEY": secrets.token_hex(32),
            "ADMIN_PASSWORD": secrets.token_hex(16),
        }
    )
    sys.path.insert(0, str(REPOSITORY / "backend"))


def render(output: Path) -> list[str]:
    from app import models  # noqa: F401  (registers every table)
    from app.core.database import Base, SessionLocal, engine
    from app.models.project import DeploymentType, Environment, Project
    from app.services.generate_from_analysis_service import build_analysis_files
    from app.services.project_analyzer_service import analyze_project_path

    Base.metadata.create_all(bind=engine)
    rendered = []
    fixtures = sorted(path for path in FIXTURES.iterdir() if path.is_dir())
    with SessionLocal() as db:
        for index, fixture in enumerate(fixtures, start=1):
            target = output / fixture.name
            shutil.copytree(fixture, target)
            analysis = analyze_project_path(db, index, 1, target)
            project = Project(
                name=fixture.name,
                environment=Environment.dev,
                deployment_type=DeploymentType.gitops,
                github_repo_url=f"https://github.com/{GITHUB_OWNER}/{fixture.name}",
            )
            for spec in build_analysis_files(project, analysis, {}, GITHUB_OWNER):
                path = target / spec["file_path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(spec["content"])
            rendered.append(fixture.name)
            print(
                f"{fixture.name}: {analysis.detected_project_type}, "
                f"{', '.join(analysis.detected_stack or [])}"
            )
    return rendered


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="empty or missing output folder")
    output = parser.parse_args().output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error(f"{output} is not empty")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="opsforge-fixtures-") as workdir:
        _configure_environment(Path(workdir) / "render.db")
        render(output)


if __name__ == "__main__":
    main()
