"""Write a small repository for a test and get the files OpsForge writes for it."""

from pathlib import Path
from unittest.mock import MagicMock

from app.models.project import DeploymentType, Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services.generate_from_analysis_service import build_analysis_files
from app.services.project_analyzer_service import read_code, save_analysis


def write_files(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


def analyze(root: Path, files: dict[str, str]) -> ProjectAnalysis:
    return save_analysis(MagicMock(), 1, 1, read_code(write_files(root, files)))


def example_project() -> Project:
    return Project(
        id=1,
        name="shop",
        environment=Environment.dev,
        deployment_type=DeploymentType.gitops,
    )


def generate(analysis: ProjectAnalysis, options: dict | None = None) -> dict[str, str]:
    specs = build_analysis_files(example_project(), analysis, options or {}, "acme")
    return {spec["file_path"]: spec["content"] for spec in specs}
