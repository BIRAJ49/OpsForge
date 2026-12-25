# OpsForge Backend

This backend serves the OpsForge dashboard: auth, project analysis, generated DevOps files, GitOps, Kubernetes visibility, security scanning, and manual healing actions.

The API is designed for the existing React dashboard at `http://localhost:5173` and is served under:

```text
http://localhost:8000/api
```

## Tech Stack

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy ORM
- Alembic migrations
- Pydantic validation
- JWT access tokens and database-backed refresh tokens
- bcrypt password hashing
- GitHub API and GitHub Container Registry adapters
- Kubernetes service boundary
- Argo CD API adapter
- Optional local Trivy CLI security scanning for development
- Rule-based incident analyzer
- Rule-based project analyzer and file generator
- Mock monitoring and logs for local/demo use

## Features

- Register, login, refresh, logout
- Email verification with 6-digit codes
- Password reset with 6-digit codes
- Roles: `USER`, `ADMIN`
- Admin seeded from environment variables
- User-owned projects and admin-wide visibility
- DevOps file generation stored in PostgreSQL
- Docker, Kubernetes, Helm, GitHub Actions, Argo CD, Terraform, and README generation
- GitHub repo and GitOps repo creation adapters
- GHCR image naming and workflow placeholders
- Deployment records and GitOps flow placeholders
- Argo CD status/sync/refresh/history endpoints
- Kubernetes resource endpoints that never expose raw secret values
- Mock monitoring and log APIs
- Incidents and rule-based analysis with optional AI help
- Manual self-healing action request, approval, and execution tracking
- Optional local Trivy scan endpoint that fails clearly when disabled or unavailable
- Audit logging for sensitive actions
- Centralized response and error format
- ZIP/GitHub project import with secret masking and generated files

## Folder Structure

```text
backend/
  app/
    main.py
    core/
    models/
    schemas/
    api/routes/
    services/
    templates/
    utils/
    tests/
  alembic/
  Dockerfile
  docker-compose.yml
  requirements.txt
  requirements-dev.txt
  .env.example
```

## Local Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Update `.env` with your PostgreSQL connection string as `DATABASE_URL`, a
strong `JWT_SECRET_KEY`, and a non-default `ADMIN_PASSWORD`.

Run PostgreSQL locally or use Docker Compose. Then run migrations:

```bash
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API docs:

```text
http://localhost:8000/docs
```

Health check:

```bash
curl http://localhost:8000/api/health
```

### Use a self-hosted model

Start your inference server with the trained adapter loaded and an OpenAI-compatible `/v1/chat/completions` endpoint. Set these values in the backend `.env`, then restart the backend.

```dotenv
AI_ENABLED=true
AI_PROVIDER=self_hosted
AI_MODEL_BASE_URL=http://127.0.0.1:8081/v1
AI_MODEL_NAME=opsforge-sft
AI_REQUEST_TIMEOUT_SECONDS=120
```

Set `AI_MODEL_NAME` to the name your inference server reports in `/v1/models`. Set `AI_MODEL_API_KEY` if the server requires a bearer token. A containerized backend needs a server address reachable from that container.

Upload a project and open **Project Analysis**. The **AI-assisted** badge shows which model produced the profile. Generated Kubernetes files must preserve the expected resource identities. The backend uses its template when the model is unavailable or the file fails that check. Incident suggestions from the self-hosted model are advisory.

## OpsMind (independent foundation)

The optional OpsMind assistant is separate from the existing AI analyzer, generator and incident assistant. Apply the additive Alembic migration in your development database, enable the flag and configure a private inference endpoint:

```dotenv
CHATBOT_ENABLED=true
CHATBOT_MODEL_BASE_URL=http://127.0.0.1:8081/v1
CHATBOT_MODEL_NAME=opsforge-chatbot
CHATBOT_REQUEST_TIMEOUT_SECONDS=25
```

Set the OpsMind model name to one actually served by your inference endpoint. OpsMind uses its own settings; it does not inherit OpenRouter or alter the existing `AI_*` provider. The configuration is disabled by default. Without a configured or responsive inference server OpsMind returns a clearly labelled limited stored-context summary. Open **OpsMind** in the user area or use **Ask OpsMind** from a generated file preview. No live operations, RAG, file modifications, CI triggers or deployment mutations are included in this phase. Do not enter secrets; use only an authorized private endpoint. See [the architecture](../docs/chatbot-architecture.md).

## Docker Setup

```bash
cd backend
cp .env.example .env
```

Set `POSTGRES_PASSWORD` in `.env` before running `docker compose up --build`.
Use a unique password, such as one generated with `openssl rand -hex 32`.
Compose uses the same value for PostgreSQL, migrations, and the backend.

If you already have a PostgreSQL volume, change the database role's password
using `\password` in `psql`, put the new value in `.env`, and recreate the
app containers. The PostgreSQL image applies `POSTGRES_PASSWORD` when it
initializes a fresh data directory.

This starts:

- `migrate` (one-shot)
- `backend`
- `postgres`
- `redis`

Compose runs `alembic upgrade head` once and requires it to finish successfully
before starting FastAPI. The production image itself never mutates the database
on startup; GitOps runs the same migration as a dedicated Argo CD PreSync Job.

## Admin Seed

On startup, the backend creates or updates the admin account from:

```text
ADMIN_EMAIL=birajadhikari49@gmail.com
ADMIN_PASSWORD=change-this-admin-password
ADMIN_NAME=Biraj Admin
```

The seeded admin is active, verified, and has role `ADMIN`.

## Email Codes

In development, `EMAIL_PROVIDER=console` prints verification and reset codes to terminal logs.

SMTP or Resend can be added later through environment variables. No real email provider is required locally.

## API Route Summary

Authentication:

- `POST /api/auth/register`
- `POST /api/auth/login`
- `POST /api/auth/refresh`
- `POST /api/auth/logout`
- `POST /api/auth/verify-email`
- `POST /api/auth/resend-verification-code`
- `POST /api/auth/forgot-password`
- `POST /api/auth/reset-password`
- `GET /api/auth/me`

Projects and files:

- `POST /api/projects`
- `GET /api/projects`
- `GET /api/projects/{project_id}`
- `PATCH /api/projects/{project_id}`
- `DELETE /api/projects/{project_id}`
- `POST /api/projects/{project_id}/generate`
- `GET /api/projects/{project_id}/generated-files`
- `GET /api/generated-files/{file_id}`
- `GET /api/generated-files/{file_id}/download`

Project analyzer:

- `POST /api/projects/upload`
- `GET /api/projects/{project_id}/upload-status`
- `POST /api/projects/import-from-github`
- `POST /api/projects/{project_id}/analyze-github-repo`
- `POST /api/projects/{project_id}/analyze`
- `GET /api/projects/{project_id}/analysis`
- `GET /api/projects/{project_id}/analysis/files`
- `POST /api/projects/{project_id}/generate-from-analysis`
- `POST /api/projects/{project_id}/regenerate-file`

## Project Analyzer Security

The analyzer never executes uploaded code. It does not run `npm install`, `pip install`, `docker build`, or arbitrary project scripts. ZIP uploads are extracted into `UPLOAD_TEMP_DIR`; path traversal, symlinks, excessive file counts, and excessive path depth/length are rejected. Compressed, uncompressed, and per-file byte limits are enforced, common dependency/build folders are ignored, binary and very large files are skipped, and `.env`, token, key, password, database URL, GitHub token, AWS key, and private key values are masked before analysis data is saved.

GitHub and GHCR:

- `POST /api/integrations/github/connect`
- `GET /api/integrations/github/status`
- `POST /api/projects/{project_id}/github/create-repo`
- `POST /api/projects/{project_id}/github/push-generated-files`
- `POST /api/projects/{project_id}/github/create-gitops-repo`
- `POST /api/projects/{project_id}/github/update-gitops-image`
- `POST /api/integrations/ghcr/connect`
- `GET /api/integrations/ghcr/status`
- `GET /api/projects/{project_id}/images`

Deployments and GitOps:

- `POST /api/projects/{project_id}/deploy`
- `GET /api/projects/{project_id}/deployments`
- `GET /api/deployments/{deployment_id}`
- `POST /api/deployments/{deployment_id}/restart`
- `POST /api/deployments/{deployment_id}/rollback`
- `POST /api/deployments/{deployment_id}/scale`
- `GET /api/projects/{project_id}/gitops/status`
- `POST /api/projects/{project_id}/gitops/sync`
- `POST /api/projects/{project_id}/gitops/refresh`
- `GET /api/projects/{project_id}/gitops/history`

Kubernetes, monitoring, logs:

- `GET /api/kubernetes/namespaces`
- `GET /api/kubernetes/pods`
- `GET /api/kubernetes/deployments`
- `GET /api/kubernetes/services`
- `GET /api/kubernetes/ingress`
- `GET /api/kubernetes/configmaps`
- `GET /api/kubernetes/secrets`
- `GET /api/kubernetes/hpa`
- `GET /api/kubernetes/pods/{pod_name}/logs`
- `GET /api/kubernetes/pods/{pod_name}/events`
- `GET /api/monitoring/overview`
- `GET /api/monitoring/cpu`
- `GET /api/monitoring/memory`
- `GET /api/monitoring/request-rate`
- `GET /api/monitoring/error-rate`
- `GET /api/monitoring/latency`
- `GET /api/monitoring/alerts`
- `GET /api/logs`
- `GET /api/logs/services`
- `GET /api/logs/search`

Incidents, AI, healing, security:

- `GET /api/incidents`
- `POST /api/incidents`
- `GET /api/incidents/{incident_id}`
- `PATCH /api/incidents/{incident_id}`
- `POST /api/incidents/{incident_id}/resolve`
- `POST /api/incidents/{incident_id}/rollback`
- `POST /api/incidents/{incident_id}/restart`
- `POST /api/incidents/{incident_id}/analyze`
- `GET /api/incidents/{incident_id}/ai-analysis`
- `POST /api/healing/analyze`
- `POST /api/healing/actions`
- `POST /api/healing/actions/{action_id}/approve`
- `POST /api/healing/actions/{action_id}/execute`
- `POST /api/security/scan/project/{project_id}`
- `GET /api/security/scans`
- `GET /api/security/scans/{scan_id}`

Admin:

- `GET /api/admin/users`
- `PATCH /api/admin/users/{user_id}/role`
- `PATCH /api/admin/users/{user_id}/disable`
- `GET /api/admin/projects`
- `GET /api/admin/deployments`
- `GET /api/admin/incidents`
- `GET /api/admin/audit-logs`
- `GET /api/admin/system-health`
- `GET /api/admin/settings`

## GitHub Integration Setup

Set:

```text
GITHUB_TOKEN=
GITHUB_USERNAME=BIRAJ49
GITHUB_DEFAULT_BRANCH=main
GITHUB_PROJECT_REPO_FORMAT=opsforge-{project-name}
GITHUB_GITOPS_REPO=opsforge-gitops
```

The API never returns the raw token. If no token is configured, GitHub endpoints return `requires_token`.

## GHCR Setup

Set:

```text
GHCR_USERNAME=BIRAJ49
GHCR_TOKEN=
GHCR_IMAGE_FORMAT=ghcr.io/BIRAJ49/{project-name}:{tag}
```

Generated GitHub Actions use placeholder secrets:

- `GHCR_USERNAME`
- `GHCR_TOKEN`
- `GITOPS_REPO_TOKEN`

## k3d Setup

Example local cluster:

```bash
k3d cluster create opsforge --agents 2
kubectl create namespace opsforge
```

Default expected context:

```text
KUBERNETES_CONTEXT=opsforge-k3d
KUBERNETES_DEFAULT_NAMESPACE=opsforge
```

Kubernetes secret endpoints only return metadata and masked values.

## Argo CD Setup

Expected values:

```text
ARGOCD_NAMESPACE=argocd
ARGOCD_APP_FORMAT={project-name}-{environment}
ARGOCD_AUTO_SYNC=true
ARGOCD_PRUNE=true
ARGOCD_SELF_HEAL=true
ARGOCD_TENANT_PROJECT=default
```

`ARGOCD_TENANT_PROJECT` is the AppProject that registered user apps belong to.
The cluster manifests define `opsforge-tenants` in
`deploy/k8s/projects/opsforge-tenants.yaml`: it admits only GitHub sources, the
`opsforge` and `opsforge-prod` namespaces and namespaced workload resources. With
a project other than `default`, Argo CD creates the app namespace and skips the
generated `k8s/namespace.yaml`. Create the AppProject before setting this value;
Argo CD rejects apps whose project does not exist.

If `ARGOCD_SERVER` and `ARGOCD_TOKEN` are not configured, Argo CD endpoints return `requires_token` or `not_connected`.

## Trivy Setup

Production images do not contain a scanner. Release dependency, source, secret,
IaC, and exact-image scans run in the centralized `CI and security gate` in GitHub
Actions, and every publish, attestation, and promotion job depends on that gate.
This keeps a large security tool and its transitive dependencies out of the
internet-facing API image.

The synchronous scan endpoint is disabled by default:

```text
TRIVY_PATH=/path/to/trivy
TRIVY_ENABLED=false
```

For local development only, install Trivy separately, keep it updated, set
`TRIVY_ENABLED=true`, and point `TRIVY_PATH` at the executable. Do not enable
this endpoint in production until scanning has been moved to an isolated,
least-privilege worker with resource and network limits.

If Trivy is not installed or disabled, scan endpoints return:

```text
Trivy is not installed or TRIVY_ENABLED=false
```

## Example Requests

Register:

```bash
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Dev User","email":"dev@example.com","password":"change-me-123"}'
```

Login:

```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"birajadhikari49@gmail.com","password":"change-this-admin-password"}'
```

Create project:

```bash
curl -X POST http://localhost:8000/api/projects \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"name":"payments-api","app_type":"fullstack","stack":"React + FastAPI + PostgreSQL + Redis","deployment_type":"gitops","environment":"dev"}'
```

Generate files:

```bash
curl -X POST http://localhost:8000/api/projects/1/generate \
  -H "Authorization: Bearer <access_token>"
```

Analyze incident:

```bash
curl -X POST http://localhost:8000/api/incidents/1/analyze \
  -H "Authorization: Bearer <access_token>"
```

## Current Limitations

- Monitoring and logs are mock services.
- Kubernetes resource endpoints are safe mock/configurable adapters unless kubeconfig support is extended.
- GitHub, GHCR, and Argo CD integrations return placeholder statuses when secrets are absent.
- Local Trivy scans are optional and require a separately installed CLI;
  production release scans run in CI/CD.
- Secret encryption at rest is marked as an extension point; raw secrets are never returned by API responses.
- Healing execution records actions but does not automatically mutate clusters by default.

## Future Improvements

- Add encrypted secret storage with KMS or Vault.
- Add Prometheus and Loki adapters.
- Add real Kubernetes execution for approved healing actions.
- Add background workers for long-running scans and deployments.
- Add Bedrock/OpenRouter/Gemini/OpenAI incident analysis adapters behind the existing AI service interface.
- Add OAuth GitHub App support.
- Add full Argo CD application lifecycle management.
