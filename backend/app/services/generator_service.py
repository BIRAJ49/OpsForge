import yaml

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services.argocd_service import (
    application_manifest,
    isolated_app_project_manifest,
)
from app.services.generate_from_analysis_service import (
    ADD_APP_USER,
    APP_USER_ID,
    FRONTEND_CONTAINER_PORT,
    FRONTEND_SERVICE_PORT,
    security_settings,
)
from app.services.namespace_service import is_isolated_project, user_app_namespace

FRONTEND_DOCKERFILE = "frontend/Dockerfile"
BACKEND_DOCKERFILE = "backend/Dockerfile"


def _image(
    project: Project, tag: str = "latest", github_username: str | None = None
) -> str:
    # Registry paths must be lowercase; GitHub logins are not.
    owner = (github_username or settings.GHCR_USERNAME).lower()
    return f"ghcr.io/{owner}/{project.name}:{tag}"


def build_files(
    project: Project,
    github_username: str | None = None,
    selected_file_paths: list[str] | None = None,
) -> list[dict[str, str]]:
    # The security settings only fit the images that the Dockerfiles below build.
    own_frontend, own_backend = (
        selected_file_paths is None or path in selected_file_paths
        for path in (FRONTEND_DOCKERFILE, BACKEND_DOCKERFILE)
    )
    frontend_port = FRONTEND_CONTAINER_PORT if own_frontend else FRONTEND_SERVICE_PORT
    owner = github_username or settings.GITHUB_USERNAME
    image = _image(project, github_username=github_username)
    app_name = project.name
    namespace = user_app_namespace(
        getattr(project.environment, "value", project.environment), project.namespace
    )
    host = namespace if is_isolated_project(project) else app_name
    # The autoscaler sets the number of pods. With a number in Git, Argo CD would keep undoing it.
    autoscaled = selected_file_paths is None or "k8s/hpa.yaml" in selected_file_paths
    backend_count = "" if autoscaled else "  replicas: 2\n"
    specs = [
        {
            "file_name": "Dockerfile.frontend",
            "file_path": FRONTEND_DOCKERFILE,
            "file_type": "docker",
            "content": f"FROM node:22-alpine\nWORKDIR /app\nCOPY package*.json ./\nRUN npm ci\nCOPY . .\nRUN npm run build\nFROM nginxinc/nginx-unprivileged:1.27-alpine\nCOPY --from=0 /app/dist /usr/share/nginx/html\nUSER {APP_USER_ID}\n",
        },
        {
            "file_name": "Dockerfile.backend",
            "file_path": BACKEND_DOCKERFILE,
            "file_type": "docker",
            "content": f'FROM python:3.12-slim\nWORKDIR /app\n{ADD_APP_USER}\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY --chown=app:app . .\nUSER app\nCMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]\n',
        },
        {
            "file_name": "docker-compose.yml",
            "file_path": "docker-compose.yml",
            "file_type": "compose",
            "content": "services:\n  backend:\n    build: ./backend\n    environment:\n      DATABASE_URL: ${DATABASE_URL:?Set DATABASE_URL in your local environment}\n  frontend:\n    build: ./frontend\n  postgres:\n    image: postgres:16\n    environment:\n      POSTGRES_DB: app\n      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in your local environment}\n  redis:\n    image: redis:7-alpine\n",
        },
        {
            "file_name": ".env.example",
            "file_path": ".env.example",
            "file_type": "env",
            "content": "# Supply the following deployment-specific variables in your untracked .env file:\n# DATABASE_URL\n# POSTGRES_PASSWORD\n# SECRET_KEY\nREDIS_URL=redis://redis:6379/0\n",
        },
        {
            "file_name": "namespace.yaml",
            "file_path": "k8s/namespace.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: Namespace\nmetadata:\n  name: {namespace}\n",
        },
        {
            "file_name": "frontend-deployment.yaml",
            "file_path": "k8s/frontend-deployment.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app_name}-frontend\n  namespace: {namespace}\nspec:\n  replicas: 2\n  selector:\n    matchLabels:\n      app: {app_name}-frontend\n  template:\n    metadata:\n      labels:\n        app: {app_name}-frontend\n    spec:\n      containers:\n        - name: frontend\n          image: {image}\n          ports:\n            - containerPort: {frontend_port}\n",
        },
        {
            "file_name": "frontend-service.yaml",
            "file_path": "k8s/frontend-service.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {app_name}-frontend\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app_name}-frontend\n  ports:\n    - port: 80\n      targetPort: {frontend_port}\n",
        },
        {
            "file_name": "backend-deployment.yaml",
            "file_path": "k8s/backend-deployment.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app_name}-backend\n  namespace: {namespace}\nspec:\n{backend_count}  selector:\n    matchLabels:\n      app: {app_name}-backend\n  template:\n    metadata:\n      labels:\n        app: {app_name}-backend\n    spec:\n      containers:\n        - name: backend\n          image: {image}\n          envFrom:\n            - secretRef:\n                name: {app_name}-secret\n            - configMapRef:\n                name: {app_name}-config\n          ports:\n            - containerPort: 8000\n",
        },
        {
            "file_name": "backend-service.yaml",
            "file_path": "k8s/backend-service.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {app_name}-backend\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app_name}-backend\n  ports:\n    - port: 8000\n      targetPort: 8000\n",
        },
        {
            "file_name": "postgres-statefulset.yaml",
            "file_path": "k8s/postgres-statefulset.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: apps/v1\nkind: StatefulSet\nmetadata:\n  name: {app_name}-postgres\n  namespace: {namespace}\nspec:\n  serviceName: {app_name}-postgres\n  replicas: 1\n  selector:\n    matchLabels:\n      app: {app_name}-postgres\n  template:\n    metadata:\n      labels:\n        app: {app_name}-postgres\n    spec:\n      containers:\n        - name: postgres\n          image: postgres:16\n          env:\n            - name: POSTGRES_PASSWORD\n              valueFrom:\n                secretKeyRef:\n                  name: {app_name}-secret\n                  key: POSTGRES_PASSWORD\n",
        },
        {
            "file_name": "postgres-service.yaml",
            "file_path": "k8s/postgres-service.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {app_name}-postgres\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app_name}-postgres\n  ports:\n    - port: 5432\n",
        },
        {
            "file_name": "redis-deployment.yaml",
            "file_path": "k8s/redis-deployment.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {app_name}-redis\n  namespace: {namespace}\nspec:\n  replicas: 1\n  selector:\n    matchLabels:\n      app: {app_name}-redis\n  template:\n    metadata:\n      labels:\n        app: {app_name}-redis\n    spec:\n      containers:\n        - name: redis\n          image: redis:7-alpine\n",
        },
        {
            "file_name": "redis-service.yaml",
            "file_path": "k8s/redis-service.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {app_name}-redis\n  namespace: {namespace}\nspec:\n  selector:\n    app: {app_name}-redis\n  ports:\n    - port: 6379\n",
        },
        {
            "file_name": "ingress.yaml",
            "file_path": "k8s/ingress.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: {app_name}\n  namespace: {namespace}\nspec:\n  ingressClassName: nginx\n  rules:\n    - host: {host}.local\n      http:\n        paths:\n          - path: /\n            pathType: Prefix\n            backend:\n              service:\n                name: {app_name}-frontend\n                port:\n                  number: 80\n",
        },
        {
            "file_name": "configmap.yaml",
            "file_path": "k8s/configmap.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {app_name}-config\n  namespace: {namespace}\ndata:\n  APP_ENV: production\n  REDIS_URL: redis://{app_name}-redis:6379/0\n",
        },
        {
            "file_name": "secret.yaml",
            "file_path": "k8s/secret.yaml",
            "file_type": "kubernetes",
            "content": f"# Provision the {app_name}-secret Secret in namespace {namespace} through your secret manager before deploying.\n# Required keys: DATABASE_URL, POSTGRES_PASSWORD, JWT_SECRET_KEY.\n# Do not commit secret values to Git.\n",
        },
        {
            "file_name": "hpa.yaml",
            "file_path": "k8s/hpa.yaml",
            "file_type": "kubernetes",
            "content": f"apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: {app_name}-backend\n  namespace: {namespace}\nspec:\n  scaleTargetRef:\n    apiVersion: apps/v1\n    kind: Deployment\n    name: {app_name}-backend\n  minReplicas: 2\n  maxReplicas: 8\n  metrics:\n    - type: Resource\n      resource:\n        name: cpu\n        target:\n          type: Utilization\n          averageUtilization: 70\n",
        },
        {
            "file_name": "Chart.yaml",
            "file_path": "helm/Chart.yaml",
            "file_type": "helm",
            "content": f"apiVersion: v2\nname: {app_name}\ndescription: OpsForge generated chart\nversion: 0.1.0\nappVersion: 0.1.0\n",
        },
        {
            "file_name": "values.yaml",
            "file_path": "helm/values.yaml",
            "file_type": "helm",
            "content": f"image:\n  repository: ghcr.io/{owner.lower()}/{app_name}\n  tag: latest\nnamespace: {namespace}\nreplicaCount: 2\nexistingSecret: {app_name}-secret\n",
        },
        {
            "file_name": "templates/deployment.yaml",
            "file_path": "helm/templates/deployment.yaml",
            "file_type": "helm",
            "content": 'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {{ .Chart.Name }}\nspec:\n  replicas: {{ .Values.replicaCount }}\n  selector:\n    matchLabels:\n      app: {{ .Chart.Name }}\n  template:\n    metadata:\n      labels:\n        app: {{ .Chart.Name }}\n    spec:\n      containers:\n        - name: app\n          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"\n          envFrom:\n            - secretRef:\n                name: {{ .Values.existingSecret | quote }}\n',
        },
        {
            "file_name": "templates/service.yaml",
            "file_path": "helm/templates/service.yaml",
            "file_type": "helm",
            "content": "apiVersion: v1\nkind: Service\nmetadata:\n  name: {{ .Chart.Name }}\nspec:\n  ports:\n    - port: 80\n      targetPort: 8000\n",
        },
        {
            "file_name": "templates/ingress.yaml",
            "file_path": "helm/templates/ingress.yaml",
            "file_type": "helm",
            "content": "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: {{ .Chart.Name }}\nspec:\n  ingressClassName: nginx\n",
        },
        {
            "file_name": "templates/configmap.yaml",
            "file_path": "helm/templates/configmap.yaml",
            "file_type": "helm",
            "content": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {{ .Chart.Name }}-config\ndata:\n  APP_ENV: production\n",
        },
        {
            "file_name": "templates/secret.yaml",
            "file_path": "helm/templates/secret.yaml",
            "file_type": "helm",
            "content": "# Provision the existingSecret specified in values.yaml through your secret manager.\n# No secret values are rendered by this chart.\n",
        },
        {
            "file_name": "templates/hpa.yaml",
            "file_path": "helm/templates/hpa.yaml",
            "file_type": "helm",
            "content": "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: {{ .Chart.Name }}\nspec:\n  minReplicas: 2\n  maxReplicas: 8\n",
        },
        {
            "file_name": "ci-cd.yml",
            "file_path": ".github/workflows/ci-cd.yml",
            "file_type": "github_actions",
            "content": f'name: OpsForge CI/CD\non:\n  push:\n    branches: [main]\njobs:\n  validate-generated-devops:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n      packages: write\n    steps:\n      - uses: actions/checkout@v4\n      - name: Validate generated files\n        run: |\n          test -f docker-compose.yml\n          test -f .env.example\n          test -d k8s\n          test -d helm\n          test -d terraform\n      - uses: docker/login-action@v3\n        with:\n          registry: ghcr.io\n          username: ${{{{ github.actor }}}}\n          password: ${{{{ secrets.GITHUB_TOKEN }}}}\n      - name: Image publishing placeholder\n        run: echo "Starter project validated. Add application source before building {image}."\n      - name: Update GitOps repo\n        run: echo "update opsforge-gitops image tag"\n',
        },
        {
            "file_name": "application.yaml",
            "file_path": "argocd/application.yaml",
            "file_type": "argocd",
            "content": f"apiVersion: argoproj.io/v1alpha1\nkind: Application\nmetadata:\n  name: {app_name}-{project.environment.value}\n  namespace: {settings.ARGOCD_NAMESPACE}\nspec:\n  project: default\n  source:\n    repoURL: https://github.com/{owner}/{settings.GITHUB_GITOPS_REPO}.git\n    targetRevision: main\n    path: apps/{app_name}/{project.environment.value}\n  destination:\n    server: https://kubernetes.default.svc\n    namespace: {namespace}\n  syncPolicy:\n    automated:\n      prune: true\n      selfHeal: true\n",
        },
        {
            "file_name": "main.tf",
            "file_path": "terraform/main.tf",
            "file_type": "terraform",
            "content": 'resource "aws_instance" "k3s" {\n  ami           = var.ami_id\n  instance_type = var.instance_type\n  subnet_id     = var.subnet_id\n  key_name      = var.key_pair_name\n}\n',
        },
        {
            "file_name": "variables.tf",
            "file_path": "terraform/variables.tf",
            "file_type": "terraform",
            "content": 'variable "aws_region" { default = "replace-with-aws-region" }\nvariable "ami_id" { default = "replace-with-ami-id" }\nvariable "instance_type" { default = "replace-with-instance-type" }\nvariable "key_pair_name" { default = "replace-with-key-pair-name" }\nvariable "vpc_id" { default = "replace-with-vpc-id" }\nvariable "subnet_id" { default = "replace-with-subnet-id" }\n',
        },
        {
            "file_name": "outputs.tf",
            "file_path": "terraform/outputs.tf",
            "file_type": "terraform",
            "content": 'output "k3s_public_ip" { value = aws_instance.k3s.public_ip }\n',
        },
        {
            "file_name": "providers.tf",
            "file_path": "terraform/providers.tf",
            "file_type": "terraform",
            "content": 'provider "aws" {\n  region = var.aws_region\n}\n',
        },
        {
            "file_name": "README.md",
            "file_path": "README.md",
            "file_type": "docs",
            "content": f"# {app_name}\n\nGenerated by OpsForge for React + FastAPI + PostgreSQL + Redis.\n\nImage: `{image}`\n\nSecrets are placeholders and must be configured securely before production deployment.\n",
        },
    ]
    backend_security = (
        security_settings(APP_USER_ID, nginx=False) if own_backend else ""
    )
    security = {
        "k8s/backend-deployment.yaml": backend_security,
        "helm/templates/deployment.yaml": backend_security,
        "k8s/frontend-deployment.yaml": security_settings(APP_USER_ID, nginx=True)
        if own_frontend
        else "",
    }
    for spec in specs:
        spec["content"] += security.get(spec["file_path"], "")
    if is_isolated_project(project):
        repo = settings.GITHUB_PROJECT_REPO_FORMAT.replace(
            "{project-name}", project.name
        )
        repo_url = project.github_repo_url or f"https://github.com/{owner}/{repo}"
        for spec in specs:
            if spec["file_path"] == "argocd/application.yaml":
                spec["content"] = yaml.safe_dump_all(
                    [
                        isolated_app_project_manifest(project, repo_url=repo_url),
                        application_manifest(project, repo_url=repo_url),
                    ],
                    sort_keys=False,
                )
    return specs


def build_file_options(
    project: Project, github_username: str | None = None
) -> list[dict[str, str]]:
    return [
        {key: file_spec[key] for key in ("file_name", "file_path", "file_type")}
        for file_spec in build_files(project, github_username)
    ]


class UnsupportedGeneratedFile(ValueError):
    pass


def generate_files(
    db: Session,
    project: Project,
    github_username: str | None = None,
    selected_file_paths: list[str] | None = None,
) -> list[GeneratedFile]:
    specs = build_files(project, github_username, selected_file_paths)
    if selected_file_paths is not None:
        selected = set(selected_file_paths)
        available = {file_spec["file_path"] for file_spec in specs}
        unsupported = selected - available
        if unsupported:
            raise UnsupportedGeneratedFile("Unsupported generated file")
        specs = [file_spec for file_spec in specs if file_spec["file_path"] in selected]

    db.execute(delete(GeneratedFile).where(GeneratedFile.project_id == project.id))
    files = [GeneratedFile(project_id=project.id, **file_spec) for file_spec in specs]
    db.add_all(files)
    db.flush()
    return files
