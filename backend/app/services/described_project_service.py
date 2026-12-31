"""Files for a project that is only described, not uploaded.

The description says which stack is meant. The files then come from the generator for
analyzed projects, so there is one set of tested templates.
"""

import re
from dataclasses import dataclass, field

from app.models.project import Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services.devops_recommendation_service import build_recommendations
from app.services.generate_from_analysis_service import build_analysis_files
from app.services.node_app_service import NODE_PORT
from app.services.project_analyzer_service import build_project_profile
from app.services.unsupported_stack_service import NoTemplateError, no_template_message

FASTAPI, DJANGO, FLASK = "FastAPI", "Django", "Flask"
EXPRESS, NESTJS = "Express", "NestJS"
REACT, NEXT, ANGULAR = "React", "Next.js", "Angular"
POSTGRES = "PostgreSQL"
VISITOR_OWNER = "your-github-user"

# The first match counts. Go is only a language with its capital letter.
BACKENDS = {
    FASTAPI: r"\bfast ?api\b",
    DJANGO: r"\bdjango\b",
    FLASK: r"\bflask\b",
    NESTJS: r"\bnest\.?js\b",
    EXPRESS: r"\bexpress(\.?js)?\b|\bnode(\.?js)?\b",
    "Java Maven": r"\bjava\b|\bspring\b|\bkotlin\b",
    "Go": r"\bgolang\b|(?-i:\bGo\b)",
}
FRONTENDS = {
    NEXT: r"\bnext\.?js\b",
    "Vue": r"\bvue(\.?js)?\b",
    ANGULAR: r"\bangular\b",
    REACT: r"\breact(\.?js)?\b|\bvite\b",
}
DATABASES = {
    POSTGRES: r"\bpostgres(ql)?\b",
    "MySQL": r"\bmysql\b|\bmariadb\b",
    "MongoDB": r"\bmongo(db)?\b",
    "SQLite": r"\bsqlite\b",
}
ANY_FRONTEND = r"\bfront-?end\b|\bdashboard\b|\bweb ?(site|page|app)\b|\blanding page\b"
OWN_BACKEND = r"\bback-?end\b|\bpython\b|\bmicroservices?\b"
ANY_BACKEND = rf"{OWN_BACKEND}|\bapis?\b"
ANY_DATABASE = r"\bdatabase\b|\bsql\b"
CACHE = r"\bredis\b|\bcach(e|ing)\b|\bqueues?\b|\bcelery\b"
# Names that are also ordinary words, or part of an address, count only as they are written.
WITHOUT_TEMPLATE = {
    "PHP": r"\bphp\b|\blaravel\b|\bsymfony\b|\bwordpress\b",
    "Ruby": r"\bruby\b|\brails\b",
    ".NET": r"(?<!\S)\.net\b|\basp\.net\b|\bdotnet\b|\bc#",
    "Rust": r"(?-i:\bRust\b)",
    "Elixir": r"\belixir\b",
    "Fastify": r"\bfastify\b",
    "Streamlit": r"\bstreamlit\b",
    "SvelteKit": r"\bsvelte ?kit\b",
    "Nuxt": r"\bnuxt(\.?js)?\b",
    "Astro": r"\bastro\.?js\b|(?-i:\bAstro\b)",
}
KNOWN_STACKS = (
    "Name one that it knows, such as React, Next.js, Vue, Angular, FastAPI, Django, "
    "Flask, Express, NestJS, Java Spring or Go."
)

PORTS = {FLASK: 5000, EXPRESS: 3000, NESTJS: 3000, "Go": 8080, "Java Maven": 8080}
PACKAGE_MANAGERS = {
    EXPRESS: "npm",
    NESTJS: "npm",
    "Go": "go modules",
    "Java Maven": "maven",
}
# Django keeps wsgi.py in a folder named after the project, which nobody has told us.
START_COMMANDS = {
    DJANGO: "python manage.py migrate --noinput && "
    'gunicorn "$(dirname */wsgi.py).wsgi" --bind 0.0.0.0:8000'
}
# What the Dockerfile expects next to it.
BACKEND_CODE = {
    FASTAPI: "`requirements.txt` with `uvicorn`, and `app/main.py` with the `app`",
    DJANGO: "`requirements.txt` with `gunicorn`, and `manage.py`",
    FLASK: "`requirements.txt` and `app.py`",
    EXPRESS: "`package.json` with a `start` script, and `package-lock.json`",
    NESTJS: "`package.json` with a `start` script, and `package-lock.json`",
    "Go": "`go.mod`, and the `main` package next to it",
    "Java Maven": "`pom.xml` that builds a JAR which runs with `java -jar`",
}

ANY_WORKFLOW = r"\bci\b|\bgithub actions?\b|\bpipelines?\b|\bworkflows?\b"
ANY_ARGOCD = r"\bgitops\b|\bargo\b|\bself[- ]healing\b|\bauto[- ]heal"
ANY_HELM = r"\bhelm\b"
ANY_KUBERNETES = (
    r"\bkubernetes\b|\bk[38]s\b|\bingress\b|\bhpa\b|\bautoscal|\bcluster\b|\brollback\b"
    f"|{ANY_ARGOCD}|{ANY_HELM}"
)
ANY_TERRAFORM = r"\bterraform\b|\baws\b|\bec2\b|\bvpc\b"

# The files of a template, in the words that a description would use.
TEMPLATES = {
    "Docker": "",
    "Kubernetes": "kubernetes",
    "CI/CD": "github actions, kubernetes",
    "Terraform": "terraform",
    "AWS Deployment": "aws, kubernetes",
    "Monitoring": "kubernetes",
    "Self-Healing DevOps": "self-healing",
}
ADVANCED = "Advanced"
BEGINNER = "Beginner"

# Sections of the guide that only make sense together with their files.
GUIDE_SECTIONS = {
    "Local Docker Compose": "docker-compose.yml",
    "GitHub Actions": ".github/",
    "Kubernetes": "k8s/",
    "Argo CD": "argocd/",
    "Helm": "helm/",
    "Terraform": "terraform/",
    "Security": "security/",
    "Deployment Plan": "docs/deployment-plan.md",
}
CONTENTS = {
    "Dockerfile": "Dockerfiles that run the app without root rights",
    "docker-compose.yml": "Docker Compose file to run everything locally",
    "k8s/": "Kubernetes manifests with health checks, resource limits and an ingress",
    "helm/": "Helm chart with the same settings",
    "argocd/": "Argo CD application that keeps the cluster in line with Git",
    ".github/": "GitHub Actions workflow that builds and publishes the images",
    "terraform/": "Terraform files for an EC2 server with K3s and a private S3 bucket",
    "security/": "Trivy settings for a security scan",
}


@dataclass
class Stack:
    backend: str | None = None
    frontend: str | None = None
    databases: list[str] = field(default_factory=list)
    redis: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        found = [self.backend, self.frontend, *self.databases]
        found.append("Redis" if self.redis else None)
        return [name.removesuffix(" Maven") for name in found if name]


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def _named(patterns: dict[str, str], text: str) -> list[str]:
    return [name for name, pattern in patterns.items() if _has(pattern, text)]


def _needs_backend(text: str, frontend: str | None, data: bool) -> bool:
    if frontend == NEXT:
        # Its server answers API requests and reads the database as well.
        return _has(OWN_BACKEND, text)
    return data or frontend is None or _has(ANY_BACKEND, text)


def _backend_notes(backend: str | None, named: bool) -> list[str]:
    if backend is None:
        return []
    notes = []
    if not named:
        notes.append(
            "The description names no backend framework, so the files assume FastAPI."
        )
    notes.append(
        f"OpsForge does not write the application. Put the backend in `backend/`: {BACKEND_CODE[backend]}."
    )
    if backend == DJANGO:
        notes.append(
            "Gunicorn does not serve static files. Add WhiteNoise to Django if the admin site or your own pages need them."
        )
    return notes


def _frontend_notes(frontend: str | None) -> list[str]:
    if frontend is None:
        return []
    scripts = "`build` and `start` scripts" if frontend == NEXT else "a `build` script"
    notes = [
        f"Put the frontend in `frontend/`: `package.json`, `package-lock.json` and {scripts}."
    ]
    if frontend == ANGULAR:
        notes.append(
            "Angular builds into a folder of its own: set `outputPath` to `dist` with an empty `browser` folder."
        )
    return notes


def read_stack(description: str, stack: str = "") -> Stack:
    """The stack that a description names. `stack` is used when it names nothing."""
    parts = {**BACKENDS, **FRONTENDS, **DATABASES, **WITHOUT_TEMPLATE}
    text = description if _named(parts, description) else f"{description}\n{stack}"
    named = next(iter(_named(BACKENDS, text)), None)
    frontend = next(iter(_named(FRONTENDS, text)), None)
    missing = [no_template_message(name) for name in _named(WITHOUT_TEMPLATE, text)]
    if missing and not named and not frontend:
        raise NoTemplateError(f"{missing[0]} {KNOWN_STACKS}")
    # Next to a stack without a template, a guess would only put another one in its place.
    if frontend is None and not missing and _has(ANY_FRONTEND, text):
        frontend = REACT
    databases = _named(DATABASES, text)
    if not databases and _has(ANY_DATABASE, text):
        databases = [POSTGRES]
    redis = _has(CACHE, text)
    backend = named
    if not missing and _needs_backend(text, frontend, bool(databases) or redis):
        backend = named or FASTAPI
    if backend is None and (missing or frontend != NEXT):
        databases, redis = [], False
    notes = [
        *missing,
        *_backend_notes(backend, named is not None),
        *_frontend_notes(frontend),
    ]
    return Stack(backend, frontend, databases, redis, notes)


def _project_type(stack: Stack) -> str:
    if stack.backend and stack.frontend:
        return "fullstack"
    return "backend" if stack.backend else "frontend"


def _analysis(stack: Stack) -> ProjectAnalysis:
    """The same facts that an analyzed repository would give."""
    managers = [PACKAGE_MANAGERS.get(stack.backend, "pip")] if stack.backend else []
    if stack.frontend:
        managers.append("npm")
    ports = {"backend": PORTS.get(stack.backend, 8000)} if stack.backend else {}
    if stack.frontend == NEXT:
        ports["frontend"] = NODE_PORT
    facts = {
        "detected_project_type": _project_type(stack),
        "detected_stack": [name for name in (stack.backend, stack.frontend) if name],
        "frontend_path": "frontend" if stack.frontend else None,
        "backend_path": "backend" if stack.backend else None,
        "package_manager": " + ".join(managers),
        "detected_databases": stack.databases,
        "detected_cache": ["Redis"] if stack.redis else [],
        "start_commands": {"backend": START_COMMANDS[stack.backend]}
        if stack.backend in START_COMMANDS
        else {},
        "detected_ports": ports,
        "deployment_notes": stack.notes,
    }
    profile = build_project_profile(facts)
    advice = build_recommendations(facts)
    return ProjectAnalysis(
        detected_project_type=facts["detected_project_type"],
        detected_stack=stack.names,
        frontend_path=facts["frontend_path"],
        backend_path=facts["backend_path"],
        detected_databases=stack.databases,
        detected_cache=facts["detected_cache"],
        detected_ports=ports,
        recommended_deployment_strategy=advice["recommended_deployment_strategy"],
        risk_score=advice["risk_score"],
        security_warnings=[],
        analysis_json={"project_profile": profile},
    )


def _guide(text: str, paths: list[str]) -> str:
    """The guide without the sections about files that are not there."""
    start, *sections = text.split("\n## ")
    kept = [start.replace("from project analysis", "from your description")]
    for section in sections:
        needed = next(
            (path for name, path in GUIDE_SECTIONS.items() if section.startswith(name)),
            "",
        )
        if any(path.startswith(needed) for path in paths):
            kept.append(section)
    return "\n## ".join(kept)


def _build(project: Project, stack: Stack, options: dict, owner: str | None) -> list:
    files = build_analysis_files(project, _analysis(stack), options, owner)
    paths = [file["file_path"] for file in files]
    for file in files:
        if file["file_path"] == "README.md":
            file["content"] = _guide(file["content"], paths)
    return files


def build_described_files(
    project: Project,
    github_username: str | None = None,
    selected_file_paths: list[str] | None = None,
    everything: bool = False,
) -> list[dict[str, str]]:
    """The files for a project of an account, or only the selected ones."""
    options: dict = {} if everything else _account_options(project)
    if selected_file_paths is not None:
        options = {"selected_file_paths": selected_file_paths}
    # The stack of a project with a choice was only guessed from the same description.
    known_stack = "" if project.depth else project.stack or ""
    stack = read_stack(project.description or "", known_stack)
    return _build(project, stack, options, github_username)


def _requested(words: str, depth: str) -> dict[str, bool]:
    advanced = depth == ADVANCED
    kubernetes = _has(ANY_KUBERNETES, words)
    return {
        "generate_kubernetes": kubernetes,
        "generate_helm": _has(ANY_HELM, words) or (kubernetes and advanced),
        "generate_argocd": _has(ANY_ARGOCD, words) or (kubernetes and advanced),
        "generate_github_actions": _has(ANY_WORKFLOW, words),
        "generate_terraform": _has(ANY_TERRAFORM, words),
        "run_security_check": advanced,
        "create_deployment_plan": kubernetes and depth != BEGINNER,
    }


def _chosen(description: str, template: str | None, depth: str) -> dict[str, bool]:
    """The files of a template, or those that the description asks for."""
    options = _requested(
        description if template is None else TEMPLATES[template], depth
    )
    if template == "Terraform":
        options |= dict.fromkeys(
            ("generate_docker", "generate_compose", "generate_env"), False
        )
    return options


def _account_options(project: Project) -> dict[str, bool]:
    """What was chosen for the project. Without a choice that is everything.

    A workflow would run in the person's repository, so it needs to be asked for.
    """
    description = project.description or ""
    if project.depth:
        return _chosen(description, project.template, project.depth)
    words = f"{description}\n{project.stack or ''}"
    return {"generate_github_actions": _has(ANY_WORKFLOW, words)}


def included(paths: list[str], texts: dict[str, str] = CONTENTS) -> list[str]:
    """What the files contain, for the result page."""
    return [
        text
        for start, text in texts.items()
        if any(path.startswith(start) or f"/{start}" in path for path in paths)
    ]


def visitor_project(name: str, description: str, template: str | None, depth: str):
    """The requested files for somebody without an account. Nothing is saved."""
    project = Project(name=name, description=description, environment=Environment.dev)
    stack = read_stack(description)
    files = _build(project, stack, _chosen(description, template, depth), VISITOR_OWNER)
    contents = {file["file_path"]: file["content"] for file in files}
    return {
        "files": contents,
        "features": included(list(contents)),
        "tools": stack.names,
    }
