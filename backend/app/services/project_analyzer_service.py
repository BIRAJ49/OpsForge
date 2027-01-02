import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.project_analysis import AnalysisFileSummary, ProjectAnalysis
from app.services import code_reader
from app.services.ai_service import suggest_project_profile
from app.services.devops_recommendation_service import build_recommendations


PACKAGE_JSON = "package.json"
REQUIREMENTS_TXT = "requirements.txt"
BACKEND_FOLDER = Path(__file__).resolve().parents[2]
LONGEST_READING_SECONDS = 40
TOO_LARGE_TO_READ = "The code is too large to read"
ANALYSIS_COLUMNS = (
    "detected_project_type",
    "detected_stack",
    "frontend_path",
    "backend_path",
    "package_manager",
    "build_commands",
    "start_commands",
    "detected_ports",
    "detected_databases",
    "detected_cache",
    "detected_env_vars",
    "existing_devops_files",
    "missing_devops_files",
    "recommended_files",
    "recommended_deployment_strategy",
    "risk_score",
    "security_warnings",
)
NODE_BACKENDS = ("Express", "NestJS")
# The generated files set these themselves, and neither of them is a secret.
PLATFORM_ENV_VARS = {"PORT", "NODE_ENV"}
# What only some apps need, so that the others have a profile without it.
FRONTEND_RUNTIME_KEYS = (
    "server_env",
    "install_with_source",
    "workspace",
    "workspace_builds",
    "system_packages",
    "port_default",
    "build_env_given",
    "build_addresses",
    "proxy_paths",
    "proxy_sockets",
    "proxy_rest",
)
BACKEND_RUNTIME_KEYS = (
    "dependency_files",
    "python_version",
    "database_url_scheme",
    "lockfile",
    "java_version",
    "go_version",
    "build_command",
    "install_with_source",
    "workspace",
    "workspace_builds",
    "system_packages",
    "port_default",
    "asset_folders",
)


# What changes in the setup when somebody uses another backend of the repository.
BACKEND_SETUP_KEYS = (
    "backend",
    "databases",
    "cache",
    "environment_variables",
    "notes",
)


@dataclass(frozen=True)
class Findings:
    """What is known about a code base, before it belongs to a project."""

    data: dict
    files: list[AnalysisFileSummary]


def read_code(root: Path) -> Findings:
    """Takes a while and may ask the AI, so it does without the database."""
    return findings_from(_describe_apart(root))


def _describe_apart(root: Path) -> dict:
    """Read the files in a program of its own, which cannot stop the server."""
    try:
        reader = subprocess.run(
            [sys.executable, "-m", code_reader.__name__, str(root.resolve())],
            cwd=BACKEND_FOLDER,
            # It gets none of the settings, because some of them are secret.
            env={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"},
            capture_output=True,
            timeout=LONGEST_READING_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(413, TOO_LARGE_TO_READ) from None
    # Less than zero: the system has stopped it, for example because of its memory.
    if reader.returncode == code_reader.TOO_LARGE or reader.returncode < 0:
        raise HTTPException(413, TOO_LARGE_TO_READ)
    if reader.returncode:
        raise RuntimeError("The code could not be read")
    return json.loads(reader.stdout)


def findings_from(description: dict) -> Findings:
    apps = description["apps"]
    detection = apps[0]["found"]
    summaries = [_summary_of(path) for path in description["important"]]
    detection["detected_env_vars"] = description["variables"]
    detection["security_warnings"] = description["warnings"]
    detection["important_files"] = [
        {"path": item.file_path, "type": item.file_type, "language": item.language}
        for item in summaries[:30]
    ]
    # The setup with one backend, without the variables in the files of another one.
    profiles = [
        build_project_profile({**app["found"], "detected_env_vars": app["variables"]})
        for app in apps
    ]
    profile = profiles[0]
    ai_diagnostics: dict = {}
    ai_profile = suggest_project_profile(detection, profile, ai_diagnostics)
    detection["project_profile"] = _only_with_template(
        ai_profile or {**profile, "ai_assisted": False}, detection["without_template"]
    )
    detection["project_profile_ai"] = ai_diagnostics
    if len(profiles) > 1:
        detection["backends"] = [
            {key: item[key] for key in BACKEND_SETUP_KEYS}
            for item in (detection["project_profile"], *profiles[1:])
        ]
        stacks = [name for app in apps for name in app["found"]["detected_stack"]]
        detection["detected_stack"] = list(dict.fromkeys(stacks))
    recs = build_recommendations(detection)
    return Findings({**detection, **recs}, summaries)


def _summary_of(path: str) -> AnalysisFileSummary:
    return AnalysisFileSummary(
        file_path=path,
        file_type=_file_type(path),
        language=_language(path),
        summary=_summary_for(path),
        important=True,
    )


def save_analysis(
    db: Session, project_id: int, owner_id: int, findings: Findings
) -> ProjectAnalysis:
    data = findings.data
    _delete_analyses(db, project_id)
    analysis = ProjectAnalysis(
        project_id=project_id,
        owner_id=owner_id,
        analysis_json=data,
        **{key: data[key] for key in ANALYSIS_COLUMNS},
    )
    analysis.files = findings.files
    db.add(analysis)
    db.flush()
    return analysis


def _only_with_template(profile: dict, without_template: dict[str, str]) -> dict:
    """Keep the AI from adding a part that no files can be generated for."""
    parts = {
        part: {**(profile.get(part) or {}), "enabled": False}
        for part in without_template
    }
    return {**profile, **parts}


def _delete_analyses(db: Session, project_id: int) -> None:
    db.execute(
        delete(AnalysisFileSummary).where(
            AnalysisFileSummary.analysis_id.in_(
                select(ProjectAnalysis.id).where(
                    ProjectAnalysis.project_id == project_id
                )
            )
        )
    )
    db.execute(delete(ProjectAnalysis).where(ProjectAnalysis.project_id == project_id))


def latest_analysis(db: Session, project_id: int) -> ProjectAnalysis | None:
    return db.scalar(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == project_id)
        .order_by(ProjectAnalysis.created_at.desc())
    )


def build_project_profile(analysis: dict) -> dict:
    frontend_runtime = analysis.get("frontend_runtime") or {}
    env_vars = sorted(
        {
            *(analysis.get("detected_env_vars") or {}).keys(),
            *(analysis.get("code_env_vars") or []),
        }
        - set(frontend_runtime.get("build_env") or [])
        - PLATFORM_ENV_VARS
    )
    return {
        "project_type": analysis.get("detected_project_type", "unknown"),
        "confidence": _profile_confidence(analysis),
        "frontend": _frontend_profile(analysis, frontend_runtime),
        "backend": _backend_profile(analysis),
        "databases": analysis.get("detected_databases") or [],
        "cache": analysis.get("detected_cache") or [],
        "environment_variables": env_vars,
        "notes": [*_profile_notes(analysis), *(analysis.get("deployment_notes") or [])],
    }


def _frontend_profile(analysis: dict, runtime: dict) -> dict:
    stack = analysis.get("detected_stack") or []
    frontend_path = analysis.get("frontend_path")
    enabled = frontend_path is not None
    build_commands = analysis.get("build_commands") or {}
    start_commands = analysis.get("start_commands") or {}
    ports = analysis.get("detected_ports") or {}
    frontend = {
        "enabled": enabled,
        "framework": _first_match(
            stack, ["React", "Next.js", "Vue", "Angular", "Vite", "Frontend"]
        )
        or "",
        "root": frontend_path or "",
        "package_manager": runtime.get("package_manager")
        or _node_package_manager(analysis.get("package_manager")),
        "lockfile": runtime.get("lockfile"),
        "install_command": runtime.get("install_command")
        or _node_install_command(analysis.get("package_manager")),
        "build_command": build_commands.get("frontend", "npm run build")
        if enabled
        else "",
        "start_command": start_commands.get("frontend", "nginx -g 'daemon off;'")
        if enabled
        else "",
        "output_dir": runtime.get("output_dir") or _frontend_output_dir(stack),
        "build_env": runtime.get("build_env") or [],
        "port": int(ports.get("frontend") or 80),
    }
    return {**frontend, **_picked(runtime, FRONTEND_RUNTIME_KEYS)}


def _picked(runtime: dict, keys: tuple[str, ...]) -> dict:
    return {key: runtime[key] for key in keys if key in runtime}


def _frontend_output_dir(stack: list[str]) -> str:
    if "Vite" in stack or "React" in stack:
        return "dist"
    if "Next.js" in stack:
        return ".next"
    return ""


def _backend_profile(analysis: dict) -> dict:
    stack = analysis.get("detected_stack") or []
    backend_path = analysis.get("backend_path")
    runtime = analysis.get("backend_runtime") or {}
    build_commands = analysis.get("build_commands") or {}
    start_commands = analysis.get("start_commands") or {}
    ports = analysis.get("detected_ports") or {}
    backend = {
        "enabled": backend_path is not None,
        "framework": _first_match(
            stack,
            [
                "FastAPI",
                "Django",
                "Flask",
                *NODE_BACKENDS,
                "Go",
                "Java Maven",
                "Java Gradle",
            ],
        )
        or "",
        "root": backend_path or "",
        "package_manager": runtime.get("package_manager")
        or _backend_package_manager(analysis.get("package_manager"), stack),
        "install_command": runtime.get(
            "install_command",
            build_commands.get("backend", _default_backend_install(stack)),
        ),
        "start_command": runtime.get("start_command")
        or start_commands.get("backend", _default_backend_start(stack)),
        "port": int(ports.get("backend") or ports.get("detected") or 8000),
        "health_path": "/health",
    }
    return {**backend, **_picked(runtime, BACKEND_RUNTIME_KEYS)}


def _first_match(values: list[str], candidates: list[str]) -> str | None:
    return next((item for item in candidates if item in values), None)


def _node_package_manager(value: str | None) -> str:
    value = value or ""
    if "pnpm" in value:
        return "pnpm"
    if "yarn" in value:
        return "yarn"
    return "npm"


def _node_install_command(value: str | None) -> str:
    manager = _node_package_manager(value)
    if manager == "npm":
        return "npm ci"
    return f"{manager} install --frozen-lockfile"


def _backend_package_manager(value: str | None, stack: list[str]) -> str:
    value = value or ""
    if "poetry" in value:
        return "poetry"
    if "maven" in value:
        return "maven"
    if "gradle" in value:
        return "gradle"
    if "go modules" in value:
        return "go"
    if any(item in stack for item in NODE_BACKENDS):
        return _node_package_manager(value)
    return "pip"


def _default_backend_install(stack: list[str]) -> str:
    if any(item in stack for item in NODE_BACKENDS):
        return "npm ci"
    if "Java Maven" in stack:
        return "mvn -B package -DskipTests"
    if "Java Gradle" in stack:
        return "gradle build -x test"
    if "Go" in stack:
        return "go build -o /app/server ."
    return f"pip install -r {REQUIREMENTS_TXT}"


def _default_backend_start(stack: list[str]) -> str:
    if "FastAPI" in stack:
        return "uvicorn app.main:app --host 0.0.0.0 --port 8000"
    if "Django" in stack:
        return "python manage.py runserver 0.0.0.0:8000"
    if "Flask" in stack:
        return "flask run --host 0.0.0.0 --port 5000"
    if any(item in stack for item in NODE_BACKENDS):
        return "npm start"
    if "Java Maven" in stack or "Java Gradle" in stack:
        return "java -jar app.jar"
    if "Go" in stack:
        return "./server"
    return ""


def _profile_confidence(analysis: dict) -> str:
    score = 0
    score += 1 if analysis.get("frontend_path") else 0
    score += 1 if analysis.get("backend_path") else 0
    score += 1 if analysis.get("start_commands") else 0
    score += 1 if analysis.get("detected_ports") else 0
    if score >= 3:
        return "high"
    return "medium" if score >= 2 else "low"


def _profile_notes(analysis: dict) -> list[str]:
    if analysis.get("without_template"):
        return []  # The missing template says more than these general notes.
    notes = []
    if analysis.get("frontend_path") is None and analysis.get("backend_path") is None:
        notes.append("Neither a frontend nor a backend root was confidently detected.")
    if not analysis.get("start_commands"):
        notes.append(
            "Start command should be reviewed before generating deployment files."
        )
    if not analysis.get("detected_ports"):
        notes.append("Runtime ports were inferred from framework defaults.")
    return notes


def _file_type(path: str) -> str:
    if path.endswith(PACKAGE_JSON):
        return "node"
    if path.endswith((REQUIREMENTS_TXT, "pyproject.toml", ".py")):
        return "python"
    if path.startswith(".github/workflows/"):
        return "github_actions"
    if path.startswith("k8s/"):
        return "kubernetes"
    if path.startswith("helm/"):
        return "helm"
    if path.startswith("terraform/"):
        return "terraform"
    return "config"


def _language(path: str) -> str:
    suffix = Path(path).suffix
    return {
        ".json": "JSON",
        ".py": "Python",
        ".js": "JavaScript",
        ".ts": "TypeScript",
        ".yaml": "YAML",
        ".yml": "YAML",
        ".tf": "HCL",
    }.get(suffix, "Text")


def _summary_for(path: str) -> str:
    name = Path(path).name
    if name == PACKAGE_JSON:
        return "Node project metadata and dependency manifest"
    if name == REQUIREMENTS_TXT:
        return "Python dependency manifest"
    if name.startswith(".env"):
        return "Environment values detected and masked"
    return "Important project or DevOps file detected during analysis"
