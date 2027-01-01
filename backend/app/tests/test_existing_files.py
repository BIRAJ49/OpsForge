"""Files that a repository has already are known, so that nobody replaces them unasked."""

from unittest.mock import Mock

from app.models.generated_file import GeneratedFile
from app.services import generate_from_analysis_service
from app.services.stack_detector_service import MAX_EXISTING_PATHS
from app.tests.sample_repositories import analyze, example_project, generate

SHOP = {
    "requirements.txt": "fastapi\nuvicorn\npsycopg2-binary\nredis\n",
    "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
    "web/package.json": '{"scripts": {"build": "vite build"}, "dependencies": {"vite": "^7"}}',
}
DOCKERFILE = "Dockerfile"
TYPES = {"k8s": "kubernetes", "web": "docker"}
NOT_OURS = ["docs/setup.md", "k8s/cronjob.yaml", "terraform/vpc.tf", "web/README.md"]


def _existing(analysis) -> list[str]:
    return analysis.analysis_json["existing_paths"]


def test_every_file_that_a_push_would_replace_is_known(tmp_path):
    generated = generate(analyze(tmp_path / "new", SHOP))
    assert len(generated) > 30
    theirs = {**dict.fromkeys(NOT_OURS, "theirs\n"), **generated, **SHOP}

    existing = _existing(analyze(tmp_path / "again", theirs))

    assert set(existing) == set(generated)


def test_a_new_repository_has_none_of_them(tmp_path):
    readme = {"README.md": "# Shop\n", "docs/README.md": "# Docs\n"}
    assert _existing(analyze(tmp_path, SHOP | readme)) == ["README.md"]


def test_files_near_the_top_count_in_a_huge_repository(tmp_path):
    services = {
        f"apps/{number}/{DOCKERFILE}": "FROM scratch\n"
        for number in range(MAX_EXISTING_PATHS)
    }
    top = {"docker-compose.yml": "services: {}\n", "readme.md": "# Shop\n"}

    existing = _existing(analyze(tmp_path, SHOP | services | top))

    assert len(existing) == MAX_EXISTING_PATHS
    assert set(top) < set(existing)


def test_new_files_fit_the_ones_that_stay(tmp_path, monkeypatch):
    analysis = analyze(tmp_path, SHOP)
    dockerfile, manifest = "web/Dockerfile", "k8s/frontend-deployment.yaml"
    save = Mock()
    monkeypatch.setattr(generate_from_analysis_service, "replace_files", save)

    def generate_again(stored: dict[str, str], paths: list[str]) -> dict[str, str]:
        project = example_project()
        project.generated_files = [
            GeneratedFile(file_path=path, file_type=TYPES[path[:3]], content=content)
            for path, content in stored.items()
        ]
        options = {"selected_file_paths": paths, "keep_other_files": True}
        generate_from_analysis_service.generate_from_analysis(
            Mock(), project, analysis, options, "acme"
        )
        specs, staying = save.call_args.args[2:]
        # Also places without a file yet: another request can fill them meanwhile.
        assert stored.keys() - set(paths) < set(staying)
        assert not set(staying) & set(paths)
        return {spec["file_path"]: spec["content"] for spec in specs}

    # Dockerfiles from an earlier version serve on port 80, as root.
    earlier = {dockerfile: "FROM nginx:1.27-alpine\nEXPOSE 80\n", manifest: "old"}

    assert "containerPort: 80\n" in generate_again(earlier, [manifest])[manifest]
    assert "EXPOSE 80\n" in generate_again(earlier, [dockerfile])[dockerfile]
    # Both are new, so nothing of the old ones counts.
    both = generate_again(earlier, [manifest, dockerfile])
    assert "EXPOSE 8080\n" in both[dockerfile]
    assert "containerPort: 8080\n" in both[manifest]
