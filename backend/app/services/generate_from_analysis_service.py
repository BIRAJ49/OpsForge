import json

import yaml
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.models.project_analysis import ProjectAnalysis
from app.services.ai_service import suggest_generated_file_content
from app.services.namespace_service import user_app_namespace

POSTGRES_PASSWORD_VAR = "POSTGRES_PASSWORD"


def generate_from_analysis(
    db: Session,
    project: Project,
    analysis: ProjectAnalysis,
    options: dict | None = None,
    github_username: str | None = None,
) -> list[GeneratedFile]:
    options = options or {}
    specs = build_analysis_files(project, analysis, options, github_username)
    specs = _ai_refine_specs(project, analysis, specs)
    db.execute(delete(GeneratedFile).where(GeneratedFile.project_id == project.id))
    files = [GeneratedFile(project_id=project.id, **spec) for spec in specs]
    db.add_all(files)
    db.flush()
    return files


def regenerate_one_file(
    db: Session,
    project: Project,
    analysis: ProjectAnalysis,
    file_path: str,
    github_username: str | None = None,
) -> GeneratedFile:
    specs = {
        spec["file_path"]: spec
        for spec in build_analysis_files(project, analysis, {}, github_username)
    }
    if file_path not in specs:
        raise ValueError("Unsupported generated file")
    existing = next(
        (f for f in project.generated_files if f.file_path == file_path), None
    )
    spec = _ai_refine_specs(project, analysis, [specs[file_path]])[0]
    if existing:
        for key, value in spec.items():
            setattr(existing, key, value)
        db.flush()
        return existing
    generated = GeneratedFile(project_id=project.id, **spec)
    db.add(generated)
    db.flush()
    return generated


def build_analysis_files(
    project: Project,
    analysis: ProjectAnalysis,
    options: dict,
    github_username: str | None = None,
) -> list[dict[str, str]]:
    app = project.name
    env = project.environment.value
    namespace = user_app_namespace(env, project.namespace)
    profile = (
        options.get("project_profile")
        or (analysis.analysis_json or {}).get("project_profile")
        or {}
    )
    frontend_profile = profile.get("frontend") or {}
    backend_profile = profile.get("backend") or {}
    frontend_path = frontend_profile.get("root") or analysis.frontend_path or "frontend"
    backend_path = backend_profile.get("root") or analysis.backend_path or "backend"
    frontend_install = frontend_profile.get("install_command") or "npm ci"
    frontend_build = frontend_profile.get("build_command") or "npm run build"
    frontend_output = frontend_profile.get("output_dir") or "dist"
    backend_install = (
        backend_profile.get("install_command")
        or (analysis.build_commands or {}).get("backend")
        or "pip install -r requirements.txt"
    )
    backend_port = int(
        backend_profile.get("port")
        or (analysis.detected_ports or {}).get("backend")
        or 8000
    )
    owner = github_username or settings.GHCR_USERNAME
    frontend_image = f"ghcr.io/{owner}/{app}-frontend:latest"
    backend_image = f"ghcr.io/{owner}/{app}-backend:latest"
    backend_start = backend_profile.get("start_command") or (
        analysis.start_commands or {}
    ).get("backend", "uvicorn app.main:app --host 0.0.0.0 --port 8000")
    postgres_database = (
        app if "PostgreSQL" in (analysis.detected_databases or []) else None
    )
    compose_setup = (
        "Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` before starting Compose.\n\n"
        if postgres_database
        else ""
    )
    specs = [
        _file(
            "Dockerfile.frontend",
            f"{frontend_path}/Dockerfile",
            "docker",
            f'FROM node:22-alpine AS build\nWORKDIR /app\nCOPY package*.json ./\nRUN {frontend_install}\nCOPY . .\nRUN {frontend_build}\n\nFROM nginx:1.27-alpine\nCOPY --from=build /app/{frontend_output} /usr/share/nginx/html\nEXPOSE 80\nCMD ["nginx", "-g", "daemon off;"]\n',
        ),
        _file(
            "Dockerfile.backend",
            f"{backend_path}/Dockerfile",
            "docker",
            _backend_dockerfile(
                backend_profile, backend_install, backend_start, backend_port
            ),
        ),
        _file(
            "docker-compose.yml",
            "docker-compose.yml",
            "compose",
            _compose_file(analysis, app, frontend_path, backend_path, backend_port),
        ),
        _file(
            ".env.example",
            ".env.example",
            "env",
            _env_example(profile, postgres_database),
        ),
        _file(
            "ci-cd.yml",
            ".github/workflows/ci-cd.yml",
            "github_actions",
            f"name: OpsForge CI/CD\non:\n  push:\n    branches: [main]\njobs:\n  build-test-push:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n      packages: write\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: 22\n      - name: Frontend build\n        working-directory: {frontend_path}\n        run: {frontend_install} && {frontend_build}\n      - uses: actions/setup-python@v5\n        with:\n          python-version: '3.12'\n      - name: Backend tests\n        working-directory: {backend_path}\n        run: |\n          {backend_install}\n          test -d tests && pytest || echo \"No backend tests directory found\"\n      - uses: docker/login-action@v3\n        with:\n          registry: ghcr.io\n          username: ${{{{ github.actor }}}}\n          password: ${{{{ secrets.GITHUB_TOKEN }}}}\n      - name: Build and push images\n        run: |\n          docker build -t {frontend_image} {frontend_path}\n          docker build -t {backend_image} {backend_path}\n          docker push {frontend_image}\n          docker push {backend_image}\n      - name: Trivy filesystem scan\n        uses: aquasecurity/trivy-action@master\n        with:\n          scan-type: fs\n          scan-ref: .\n",
        ),
        _file(
            "namespace.yaml",
            "k8s/namespace.yaml",
            "kubernetes",
            f"apiVersion: v1\nkind: Namespace\nmetadata:\n  name: {namespace}\n",
        ),
        _file(
            "backend-deployment.yaml",
            "k8s/backend-deployment.yaml",
            "kubernetes",
            _deployment(app, "backend", namespace, backend_image, backend_port),
        ),
        _file(
            "frontend-deployment.yaml",
            "k8s/frontend-deployment.yaml",
            "kubernetes",
            _deployment(app, "frontend", namespace, frontend_image, 80),
        ),
        _file(
            "services.yaml",
            "k8s/services.yaml",
            "kubernetes",
            f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {app}-backend\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app}-backend\n  ports:\n    - port: {backend_port}\n      targetPort: {backend_port}\n---\napiVersion: v1\nkind: Service\nmetadata:\n  name: {app}-frontend\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app}-frontend\n  ports:\n    - port: 80\n      targetPort: 80\n",
        ),
        _file(
            "postgres-redis.yaml",
            "k8s/postgres-redis.yaml",
            "kubernetes",
            f"apiVersion: apps/v1\nkind: StatefulSet\nmetadata:\n  name: {app}-postgres\n  namespace: {namespace}\nspec:\n  serviceName: {app}-postgres\n  replicas: 1\n  selector:\n    matchLabels:\n      app: {app}-postgres\n  template:\n    metadata:\n      labels:\n        app: {app}-postgres\n    spec:\n      containers:\n        - name: postgres\n          image: postgres:16-alpine\n          envFrom:\n            - secretRef:\n                name: {app}-secret\n---\napiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app}-redis\n  namespace: {namespace}\nspec:\n  selector:\n    matchLabels:\n      app: {app}-redis\n  template:\n    metadata:\n      labels:\n        app: {app}-redis\n    spec:\n      containers:\n        - name: redis\n          image: redis:7-alpine\n",
        ),
        _file(
            "configmap-secret.yaml",
            "k8s/configmap-secret.yaml",
            "kubernetes",
            f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {app}-config\n  namespace: {namespace}\ndata:\n  APP_ENV: {env}\n  REDIS_URL: redis://{app}-redis:6379/0\n---\napiVersion: v1\nkind: Secret\nmetadata:\n  name: {app}-secret\n  namespace: {namespace}\ntype: Opaque\nstringData:\n  DATABASE_URL: replace-with-database-url\n  POSTGRES_PASSWORD: replace-with-secure-password\n  JWT_SECRET_KEY: replace-with-secure-secret\n",
        ),
        _file(
            "ingress-hpa.yaml",
            "k8s/ingress-hpa.yaml",
            "kubernetes",
            f"apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: {app}\n  namespace: {namespace}\nspec:\n  ingressClassName: nginx\n  rules:\n    - host: {app}.local\n      http:\n        paths:\n          - path: /\n            pathType: Prefix\n            backend:\n              service:\n                name: {app}-frontend\n                port:\n                  number: 80\n---\napiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: {app}-backend\n  namespace: {namespace}\nspec:\n  scaleTargetRef:\n    apiVersion: apps/v1\n    kind: Deployment\n    name: {app}-backend\n  minReplicas: 2\n  maxReplicas: 8\n  metrics:\n    - type: Resource\n      resource:\n        name: cpu\n        target:\n          type: Utilization\n          averageUtilization: 70\n",
        ),
        _file(
            "Chart.yaml",
            "helm/Chart.yaml",
            "helm",
            f"apiVersion: v2\nname: {app}\ndescription: OpsForge generated Helm chart\nversion: 0.1.0\nappVersion: 0.1.0\n",
        ),
        _file(
            "values.yaml",
            "helm/values.yaml",
            "helm",
            f"namespace: {namespace}\nfrontend:\n  image: {frontend_image}\nbackend:\n  image: {backend_image}\nreplicaCount: 2\ningress:\n  host: {app}.local\n",
        ),
        _file(
            "templates/all.yaml",
            "helm/templates/all.yaml",
            "helm",
            "{{- /* See k8s manifests for expanded resources. Keep values synced here before production use. */ -}}\n",
        ),
        _file(
            "application.yaml",
            "argocd/application.yaml",
            "argocd",
            f"apiVersion: argoproj.io/v1alpha1\nkind: Application\nmetadata:\n  name: {app}-{env}\n  namespace: {settings.ARGOCD_NAMESPACE}\nspec:\n  project: default\n  source:\n    repoURL: https://github.com/{owner}/{settings.GITHUB_GITOPS_REPO}.git\n    targetRevision: main\n    path: apps/{app}/{env}\n  destination:\n    server: https://kubernetes.default.svc\n    namespace: {namespace}\n  syncPolicy:\n    automated:\n      prune: true\n      selfHeal: true\n",
        ),
        _file(
            "main.tf",
            "terraform/main.tf",
            "terraform",
            'resource "aws_security_group" "k3s" {\n  name        = "opsforge-k3s"\n  description = "K3s starter access"\n}\n\nresource "aws_instance" "k3s" {\n  ami           = var.ami_id\n  instance_type = var.instance_type\n  key_name      = var.key_pair_name\n  vpc_security_group_ids = [aws_security_group.k3s.id]\n}\n\nresource "aws_s3_bucket" "artifacts" {\n  bucket = var.artifact_bucket_name\n}\n',
        ),
        _file(
            "variables.tf",
            "terraform/variables.tf",
            "terraform",
            'variable "aws_region" { default = "replace-with-aws-region" }\nvariable "ami_id" { default = "replace-with-ami-id" }\nvariable "instance_type" { default = "t3.medium" }\nvariable "key_pair_name" { default = "replace-with-key-pair" }\nvariable "artifact_bucket_name" { default = "replace-with-unique-bucket" }\n',
        ),
        _file(
            "trivy.yaml",
            "security/trivy.yaml",
            "security",
            "scan:\n  scanners:\n    - vuln\n    - secret\n    - misconfig\nseverity:\n  - HIGH\n  - CRITICAL\n",
        ),
        _file(
            "README.md",
            "README.md",
            "docs",
            f"# {project.name}\n\nGenerated by OpsForge from project analysis.\n\n## Stack\n{', '.join(analysis.detected_stack)}\n\n{_node_dependencies_markdown(analysis)}## Local Docker Compose\n\n{compose_setup}```bash\ndocker compose up --build\n```\n\n## GitHub Actions and GHCR\n\nThe generated workflow uses GitHub Actions `GITHUB_TOKEN` to publish images to GHCR in the connected GitHub account. Add `GITOPS_REPO_TOKEN` only when updating a separate GitOps repository.\n\n## k3d and Argo CD\n\n```bash\nk3d cluster create opsforge\nkubectl apply -f k8s/\nkubectl apply -f argocd/application.yaml\n```\n\n## Security\n\nRun Trivy before deployment and replace all placeholder secrets.\n\n## Deployment Plan\n\nStrategy: {analysis.recommended_deployment_strategy}\nRisk score: {analysis.risk_score}\n",
        ),
        _file(
            "deployment-plan.md",
            "docs/deployment-plan.md",
            "docs",
            f"# Deployment Plan\n\nEnvironment: {env}\nTarget namespace: {namespace}\nStrategy: {analysis.recommended_deployment_strategy}\n\n1. Review generated files.\n2. Configure secrets.\n3. Build and push GHCR images.\n4. Apply GitOps manifests.\n5. Validate probes, logs, and security scan results.\n",
        ),
        _file(
            "risk-report.md",
            "docs/risk-report.md",
            "docs",
            f"# Risk Report\n\nRisk score: {analysis.risk_score}\n\nWarnings:\n"
            + "\n".join(f"- {item}" for item in analysis.security_warnings),
        ),
    ]
    return [spec for spec in specs if _selected(spec, options)]


def _ai_refine_specs(
    project: Project, analysis: ProjectAnalysis, specs: list[dict[str, str]]
) -> list[dict[str, str]]:
    project_profile = (analysis.analysis_json or {}).get("project_profile") or {}
    project_context = {
        "name": project.name,
        "environment": project.environment.value,
        "deployment_type": project.deployment_type.value,
        "namespace": user_app_namespace(project.environment.value, project.namespace),
        "github_repo_url_configured": bool(project.github_repo_url),
        "profile": project_profile,
    }
    analysis_context = {
        "detected_project_type": analysis.detected_project_type,
        "detected_stack": analysis.detected_stack,
        "frontend_path": analysis.frontend_path,
        "backend_path": analysis.backend_path,
        "package_manager": analysis.package_manager,
        "build_commands": analysis.build_commands,
        "start_commands": analysis.start_commands,
        "detected_ports": analysis.detected_ports,
        "node_packages": (analysis.analysis_json or {}).get("node_packages", {}),
        "detected_databases": analysis.detected_databases,
        "detected_cache": analysis.detected_cache,
        "detected_env_var_names": sorted((analysis.detected_env_vars or {}).keys()),
        "recommended_deployment_strategy": analysis.recommended_deployment_strategy,
        "risk_score": analysis.risk_score,
        "security_warnings": (analysis.security_warnings or [])[:12],
    }
    refined_specs = []
    diagnostics = []
    for spec in specs:
        file_diagnostics: dict = {"file_path": spec["file_path"]}
        refined = suggest_generated_file_content(
            spec, project_context, analysis_context, file_diagnostics
        )
        diagnostics.append(file_diagnostics)
        refined_specs.append(refined or spec)
    if diagnostics:
        analysis.analysis_json = {
            **(analysis.analysis_json or {}),
            "generated_files_ai": diagnostics,
        }
    return refined_specs


def _file(
    file_name: str, file_path: str, file_type: str, content: str
) -> dict[str, str]:
    return {
        "file_name": file_name,
        "file_path": file_path,
        "file_type": file_type,
        "content": content,
    }


def _selected(spec: dict[str, str], options: dict) -> bool:
    path = spec["file_path"]
    file_type = spec["file_type"]
    selected_file_paths = options.get("selected_file_paths")
    if selected_file_paths is not None:
        return path in set(selected_file_paths)
    if file_type == "docker":
        return bool(options.get("generate_docker", True))
    if file_type == "compose":
        return bool(options.get("generate_compose", True))
    if file_type == "env":
        return bool(options.get("generate_env", True))
    if file_type == "github_actions":
        return bool(options.get("generate_github_actions", True))
    if file_type == "kubernetes":
        return bool(options.get("generate_kubernetes", True))
    if file_type == "helm":
        return bool(options.get("generate_helm", True))
    if file_type == "argocd":
        return bool(options.get("generate_argocd", True)) and bool(
            options.get("generate_kubernetes", True)
        )
    if file_type == "terraform":
        return bool(options.get("generate_terraform", True))
    if file_type == "security":
        return bool(options.get("run_security_check", True))
    if path == "README.md":
        return bool(options.get("generate_readme", True))
    if path == "docs/deployment-plan.md":
        return bool(options.get("create_deployment_plan", True))
    if path == "docs/risk-report.md":
        return bool(options.get("run_security_check", True))
    return True


def _deployment(app: str, component: str, namespace: str, image: str, port: int) -> str:
    return f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app}-{component}\n  namespace: {namespace}\nspec:\n  replicas: 2\n  selector:\n    matchLabels:\n      app: {app}-{component}\n  template:\n    metadata:\n      labels:\n        app: {app}-{component}\n    spec:\n      containers:\n        - name: {component}\n          image: {image}\n          ports:\n            - containerPort: {port}\n          resources:\n            requests:\n              cpu: 100m\n              memory: 128Mi\n            limits:\n              cpu: 500m\n              memory: 512Mi\n          readinessProbe:\n            tcpSocket:\n              port: {port}\n            initialDelaySeconds: 10\n            periodSeconds: 10\n          livenessProbe:\n            tcpSocket:\n              port: {port}\n            initialDelaySeconds: 30\n            periodSeconds: 20\n"


def _compose_file(
    analysis: ProjectAnalysis,
    name: str,
    frontend_path: str,
    backend_path: str,
    backend_port: int,
) -> str:
    backend = {
        "build": f"./{backend_path}",
        "ports": [f"{backend_port}:{backend_port}"],
    }
    services = {
        "frontend": {
            "build": f"./{frontend_path}",
            "ports": ["5173:80"],
            "depends_on": ["backend"],
        },
        "backend": backend,
    }
    if analysis.detected_env_vars:
        backend["env_file"] = ".env"

    compose = {"services": services}
    dependencies = {}
    if "PostgreSQL" in (analysis.detected_databases or []):
        dependencies["postgres"] = {"condition": "service_healthy"}
        services["postgres"] = {
            "image": "postgres:16-alpine",
            "environment": {
                "POSTGRES_DB": name,
                "POSTGRES_USER": "postgres",
                POSTGRES_PASSWORD_VAR: f"${{{POSTGRES_PASSWORD_VAR}}}",
            },
            "volumes": ["postgres-data:/var/lib/postgresql/data"],
            "healthcheck": {
                "test": ["CMD-SHELL", "pg_isready -U postgres"],
                "interval": "10s",
                "timeout": "5s",
                "retries": 5,
            },
        }
        compose["volumes"] = {"postgres-data": None}
    if "Redis" in (analysis.detected_cache or []):
        dependencies["redis"] = {"condition": "service_started"}
        services["redis"] = {"image": "redis:7-alpine"}
    if dependencies:
        backend["depends_on"] = dependencies
    return yaml.safe_dump(compose, sort_keys=False)


def _node_dependencies_markdown(analysis: ProjectAnalysis) -> str:
    packages = (analysis.analysis_json or {}).get("node_packages", {})
    lines = [
        f"- `{name}` `{version}` (`{root}`)"
        for root in dict.fromkeys((analysis.frontend_path, analysis.backend_path))
        for name, version in packages.get(root, {}).get("versions", {}).items()
    ]
    return "\n".join(["## Declared Node dependencies", *lines, "", ""]) if lines else ""


def _backend_dockerfile(
    profile: dict, install_command: str, start_command: str, port: int
) -> str:
    start = json.dumps(["sh", "-c", start_command])
    manager = str(profile.get("package_manager") or "").lower()
    framework = str(profile.get("framework") or "").lower()
    if manager in {"npm", "pnpm", "yarn"} or framework in {"express", "nestjs"}:
        return f"FROM node:22-alpine\nWORKDIR /app\nCOPY package*.json ./\nRUN {install_command or 'npm ci'}\nCOPY . .\nEXPOSE {port}\nCMD {start}\n"
    if manager == "go" or framework == "go":
        return f'FROM golang:1.23-alpine AS build\nWORKDIR /src\nCOPY . .\nRUN go build -o /app/server ./...\n\nFROM alpine:3.20\nWORKDIR /app\nCOPY --from=build /app/server ./server\nEXPOSE {port}\nCMD ["./server"]\n'
    if manager in {"maven", "gradle"} or "java" in framework:
        build_command = install_command or "mvn package -DskipTests"
        return f'FROM eclipse-temurin:21-jdk AS build\nWORKDIR /app\nCOPY . .\nRUN {build_command}\n\nFROM eclipse-temurin:21-jre\nWORKDIR /app\nCOPY --from=build /app/target/*.jar app.jar\nEXPOSE {port}\nCMD ["java", "-jar", "app.jar"]\n'
    return f"FROM python:3.12-slim\nENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\nWORKDIR /app\nCOPY requirements.txt ./\nRUN {install_command or 'pip install -r requirements.txt'}\nCOPY . .\nEXPOSE {port}\nCMD {start}\n"


def _env_example(profile: dict, postgres_database: str | None) -> str:
    names = profile.get("environment_variables") or []
    if not names:
        names = ["DATABASE_URL", "REDIS_URL", "JWT_SECRET_KEY"]
    values = []
    if postgres_database:
        values.append(f"{POSTGRES_PASSWORD_VAR}=")
        names = [name for name in names if name != POSTGRES_PASSWORD_VAR]
    for name in names:
        if name == "DATABASE_URL":
            value = (
                f"postgresql://postgres:${{POSTGRES_PASSWORD}}@postgres:5432/{postgres_database}"
                if postgres_database
                else "replace-with-database-url"
            )
        elif name == "REDIS_URL":
            value = "redis://redis:6379/0"
        else:
            value = "replace-with-secure-value"
        values.append(f"{name}={value}")
    return "\n".join(values) + "\n"
