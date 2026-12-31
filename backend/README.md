# OpsForge Backend

FastAPI (Python 3.12), PostgreSQL, SQLAlchemy and Alembic. This service provides
authentication, project/file persistence, bounded project analysis, GitHub
publication, GitOps/Kubernetes integration, telemetry, incidents, audit logs and
healing action records. Read [architecture](../docs/architecture.md) for product
and infrastructure trust boundaries and the [API index](../docs/api-reference.md)
for actual route paths.

## Local development

Use Python 3.12, PostgreSQL 16 and Redis. Install the development requirements:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
test -f .env || cp .env.example .env
```

Set `DATABASE_URL` to a non-empty connection string for your local database.
Set `REDIS_URL`, a unique `JWT_SECRET_KEY`, a non-default `ADMIN_PASSWORD`, and
the desired `ADMIN_EMAIL`. Start PostgreSQL/Redis, then:

```bash
alembic upgrade head
alembic check
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API base: http://localhost:8000/api. Swagger UI: http://localhost:8000/docs.
OpenAPI: http://localhost:8000/openapi.json. The production frontend proxy exposes
`/api/`, not the backend's documentation/metrics endpoints automatically.

```bash
curl -fsS http://localhost:8000/api/health/live
curl -fsS http://localhost:8000/api/health/ready
```

`/api/health` and `/api/health/live` indicate the process responds;
`/api/health/ready` also queries PostgreSQL and returns 503 when unavailable.
`/metrics` exposes Prometheus counters/histograms using bounded route labels
rather than user-supplied paths. Keep this endpoint internal.

### Backend-only Docker Compose

In `backend/`, create `.env` from the example if absent and set a unique hex
`POSTGRES_PASSWORD`, JWT/admin values, and local email settings. Hex avoids
connection-URL escaping issues; Compose overrides `DATABASE_URL` and
`REDIS_URL` for container services.

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

PostgreSQL (5432), Redis (6379) and API (8000) are exposed to the development
host; do not expose these ports on an Internet-facing server. The one-shot
`migrate` service must succeed before the API starts. GitOps runs migration as a
dedicated Job; the image entrypoint does not run migrations. For the complete
frontend/API stack use root Compose as documented in the [root README](../README.md).

Changing an existing PostgreSQL volume's password requires changing the DB role
password as well as the env file; the image initialization variable only works
on a new volume. Preserve and back up the existing volume.

## Source layout

`app/main.py` registers routes/middleware and readiness/metrics; `app/core/`
contains configuration, DB, auth checks, logging and errors; `app/models/` and
`app/schemas/` define persistence and validation. `app/api/routes/` coordinates
HTTP requests; `app/services/` implements generation, analysis and external
adapters; `app/utils/` handles masking/build/report helpers; `app/tests/` and
`alembic/versions/` contain tests and schema history. User-facing generated
templates are constructed in `generator_service.py` and
`generate_from_analysis_service.py`, not by executing uploaded projects.

## Configuration

The source of truth is [app/core/config.py](app/core/config.py); use
[`.env.example`](.env.example) as the starting template. Actual deployment ConfigMaps
and secret values can differ. Production and staging reject weak/default JWT and
admin passwords. Keep `.env` owner-readable only and never commit it.

| Group | Variables and behavior |
| --- | --- |
| API/DB | `APP_ENV`, `APP_DEBUG`, `DATABASE_URL`, `REDIS_URL`, `CORS_ORIGINS`, `FRONTEND_URL` |
| Auth | `JWT_SECRET_KEY`, `JWT_ALGORITHM`, token expiry settings, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` |
| Email | `EMAIL_PROVIDER=console\|smtp\|resend`, SMTP and Resend values; console is for local development only. With a mail account, the backend also checks the apps every minute and sends [email alerts](../docs/email-alerts.md) |
| GitHub | `GITHUB_*` defaults, user-specific connection, `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `GITHUB_OAUTH_REDIRECT_URI` |
| Registry | `GHCR_REGISTRY`, `GHCR_USERNAME`, `GHCR_TOKEN`, `GHCR_IMAGE_FORMAT` |
| Kubernetes | `KUBERNETES_MODE=kubeconfig\|incluster`, `KUBECONFIG_PATH`, `KUBERNETES_CONTEXT`, namespace/type settings |
| Argo CD | `ARGOCD_SERVER`, `ARGOCD_TOKEN`, `ARGOCD_NAMESPACE`, `ARGOCD_APP_FORMAT`, `ARGOCD_TENANT_PROJECT`, sync/prune/self-heal flags |
| Analysis | `MAX_UPLOAD_SIZE_MB`, file/count/depth/path limits, `UPLOAD_TEMP_DIR`, `ALLOW_GITHUB_IMPORT`, `ALLOW_ZIP_UPLOAD`, cleanup toggle |
| AI | `AI_ENABLED`, `AI_PROVIDER`, `AI_REQUEST_TIMEOUT_SECONDS`, `AI_GENERATION_BUDGET_SECONDS`, `AI_GENERATION_CONCURRENCY`, provider settings |
| Telemetry | `MONITORING_MODE=mock\|prometheus`, `PROMETHEUS_URL`, query timeout; `LOGS_MODE=off\|loki`, `LOKI_URL`, namespace/timeout |
| On-demand scan | `TRIVY_ENABLED=false` by default; `TRIVY_PATH` only for a separately installed local scanner |
| Separate scanner | `SCANNER_URL` empty by default; address of `app/scanner.py` running with its own limits ([Security scans](../docs/security-scans.md)) |

The backend upload-size default is 50 MB in code and the example env opts into
500 MB; the frontend Nginx proxy independently limits requests to 50 MiB.
The effective limit is the smallest limit across the edge, proxy, and backend.
Treat bigger analysis limits as deliberate capacity decisions, not promises.

## Authentication and authorization

The app seeds/updates an active, verified admin from the configured admin
values on startup. Do not reuse the example admin password or actual production
credentials in development. Registration and password recovery use six-digit
email codes; console email can print codes in development, so configure a real
provider before public use. The bearer JWT access token requires an active and
verified user; refresh tokens are database-backed. Rate limits in
`core/permissions.py` are in process, not a distributed edge rate limiter.

Admin endpoints enforce the admin role. Project lookups enforce ownership;
users see assigned namespaces and admins have broader visibility. Do not
treat API checks and shared cluster credentials alone as hostile-tenant isolation.

## Project analysis and file generation

ZIP uploads and GitHub archive imports inspect source/configuration, not
execute it. The extractor rejects traversal, symlinks, oversized/deep paths
and excessive files, with compressed/uncompressed size limits. Common build
and dependency files are skipped and sensitive values are masked in analysis.
These are heuristic defenses; review output for sensitive values and unsafe
configuration.

The API stores project and analysis records, supports profile edits, selected
generation options and individual regeneration, and returns file/ZIP/PDF
downloads. Generated GitHub Actions is optional for analyzed projects (default
off). CI is not run by upload or generation. See
[AI contract](../docs/ai-and-dataset.md).

## External integrations

- **GitHub:** end-user PAT or OAuth connection is required to push a project's
  generated files. The callback must match the configured redirect URL and
  frontend origin. Select an existing branch (or create a new one from it);
  the API never force-pushes over a protected branch. Review the resulting
  commit/PR in the destination repository. A generated user's workflow is
  distinct from OpsForge application CI.
- **GHCR:** configure platform read access when necessary. Generated workflows
  have their own repository credentials and permissions. Never copy OpsForge
  deployment credentials into generated projects.
- **Kubernetes:** the adapter loads the configured kubeconfig context or
  in-cluster credentials and returns disconnected/error states if unavailable.
  The current router does not expose a Kubernetes Secrets listing endpoint.
  For a local k3d cluster, select an actual context from `kubectl config get-contexts`
  (do not assume the configured default exists). Use a least-privilege identity.
- **Argo CD:** configure server/token and create the AppProject before using
  `ARGOCD_TENANT_PROJECT`. Legacy manifests contain `opsforge-tenants`; use
  the reviewed GitOps repo policy on the target cluster. User app registration,
  sync and refresh endpoints can make changes when configured. They are not
  the release process for OpsForge itself.
- **Monitoring/logs:** Prometheus and Loki adapters are implemented. Local
  defaults are mock metrics and no logs. When Loki is off or fails, log requests
  answer `unavailable` without rows.
  Prometheus overview request/error/latency queries currently measure Kubernetes
  API server traffic, not OpsForge HTTP SLOs. Logs are namespace constrained.
- **Healing:** production restart, scale and rollback actions require ADMIN
  approval in the service. A restart goes through Kubernetes; scale and
  rollback open a pull request. Neither proves recovery, so check the returned
  status and cluster evidence ([Healing actions](../docs/healing-actions.md)).
- **Trivy:** the API container deliberately has no scanner. For isolated local
  development, install Trivy separately and set `TRIVY_PATH` and
  `TRIVY_ENABLED=true` ([Security scans](../docs/security-scans.md)). The
  production release gate scans exact images and dependencies in GitHub
  Actions. Do not enable synchronous on-demand scans in the public backend
  without a constrained worker.

Integration secrets, such as GitHub tokens, are encrypted in the database and
masked in status responses. The key is derived from `JWT_SECRET_KEY`. Changing
that value therefore signs everybody out and disconnects GitHub, and users have
to connect it again. Database backups from before migration 0012 still hold
readable secrets. Revoke those tokens, or delete the backups.

## AI configuration

Rule-based analysis/templates are the default and remain available when model
assistance fails. See [AI and dataset guide](../docs/ai-and-dataset.md) for
OpenRouter/self-hosted model setup, exact response schemas, validation limits
and training requirements. Inference is not training, and this repository
does not automatically fine-tune on uploaded projects.

## OpsMind (independent foundation)

OpsMind is optional and separate from the existing AI analyzer, generator and
incident assistant. Apply the additive Alembic migration `0006_opsmind_foundation`
in the development database, then configure a private inference endpoint:

```dotenv
CHATBOT_ENABLED=true
CHATBOT_MODEL_BASE_URL=http://127.0.0.1:8081/v1
CHATBOT_MODEL_NAME=opsforge-chatbot
CHATBOT_REQUEST_TIMEOUT_SECONDS=25
```

Set the model name to one actually served by the configured endpoint. OpsMind
uses its own settings and does not change the existing `AI_*` provider. The
feature is disabled by default. Without a responsive inference server, it
returns a clearly labelled limited stored-context summary. Open **OpsMind**
in the user area or select **Ask OpsMind** on a generated file preview. The
canonical API prefix is `/api/opsmind`; `/api/chatbot` remains compatible.
OpsMind operational evidence is read-only. Dataset retrieval, file changes,
CI triggers, and deployment mutations remain outside this phase. Do not enter secrets; use
only an authorized private endpoint. See the
[OpsMind architecture](../docs/chatbot-architecture.md).

Enable `CHATBOT_RUNTIME_ENABLED=true` only after reviewing the Kubernetes,
Argo CD, Prometheus, and Loki connections. Live evidence requires a verified
dedicated project namespace, owned Argo application, and tracked workloads.
It never uses mock or shared-namespace telemetry. CI evidence is limited to
linked GitHub Actions metadata using the caller’s GitHub connection.
Stored deployment, incident and scan records remain available independently.

## Testing

With development dependencies installed and an isolated test database (never
a production DB), set `APP_ENV=test` and appropriate test-only connection/admin/JWT
values. From this directory:

```bash
python -m ruff check app alembic
python -m alembic upgrade head
python -m alembic check
python -m pytest -q --cov=app --cov-fail-under=60 --cov-report=term-missing
```

CI uses PostgreSQL and verifies migrations before tests. Ruff formatting is
enforced on changed Python files; full-tree lint remains required. See
[GitHub rulesets](../docs/github-rulesets.md) for dependency, image, secret,
IaC and SonarQube checks.

## API conventions

Most JSON endpoints return `{"success":true,"message":"...","data":{...}}` or
`{"success":false,"message":"...","error_code":"..."}` with an appropriate HTTP
status. Binary/text downloads, redirects, metrics and OpenAPI are exceptions.
Use `Authorization: Bearer ACCESS_TOKEN` for protected endpoints. Use the
local Swagger UI for request schemas, status codes and interactive inspection;
the [API index](../docs/api-reference.md) is a navigational inventory.

### OpsMind approved knowledge and fine-tuned model

OpsMind can retrieve up to three references from the existing reviewed,
versioned SQLite FTS5 knowledge index. Follow the
[knowledge preparation workflow](../docs/chatbot-knowledge-pipeline.md), mount
the approved index read-only, and set `CHATBOT_KNOWLEDGE_PATH` to its path.
Do not configure unreviewed corpus exports. Only provenance and citations
are persisted as retrieved evidence; retrieved text is provided to the
configured model for advisory reasoning. Responses distinguish suggestions
from validated repairs.

The fine-tuned Qwen adapter is served separately on an authenticated,
OpenAI-compatible chat-completions endpoint. Configure:
```dotenv
CHATBOT_ENABLED=true
CHATBOT_KNOWLEDGE_ENABLED=true
CHATBOT_KNOWLEDGE_PATH=<operator-mounted-index.sqlite>
CHATBOT_MODEL_BASE_URL=<private-model-server>/v1
CHATBOT_MODEL_NAME=<published-fine-tuned-model-id>
CHATBOT_MODEL_JSON_MODE=true
```
Set `CHATBOT_MODEL_API_KEY` via the existing secret mechanism if required.
JSON mode sends the schema of the answer, so the server must accept
`response_format` with the type `json_schema`; llama.cpp's `llama-server` does.
Set JSON mode false only if the server cannot accept it; the backend still
strictly validates JSON and citations. When an answer is rejected, the log line
`opsmind_model_answer` names the reason without any content. Do not
enable production inference until the actual adapter is served, its
evaluation and capacity gates pass, and the endpoint's model contract has
been tested. Missing or invalid model answers remain explicitly degraded,
with matching reference citations where available, never claimed as trained
model output or executed repairs.

### Production Qwen pilot connection

The separately deployed CPU server serves the checkpoint-968 adapter as
`opsforge-sft` over its private ClusterIP and bearer authentication. Configure
only the independent OpsMind settings. Keep the generation and project-analysis
provider unchanged.

```dotenv
CHATBOT_ENABLED=true
CHATBOT_RUNTIME_ENABLED=true
CHATBOT_MODEL_BASE_URL=http://opsforge-qwen.opsforge-production.svc.cluster.local:8081/v1
CHATBOT_MODEL_NAME=opsforge-sft
CHATBOT_MODEL_AUTH_REQUIRED=true
CHATBOT_MODEL_INPUT_BYTES=6000
CHATBOT_MODEL_MAX_TOKENS=256
CHATBOT_REQUEST_TIMEOUT_SECONDS=60
```

Supply `CHATBOT_MODEL_API_KEY` from the existing operator-managed Qwen Secret,
never from Git. The adapter trims surrounding whitespace from the mounted key,
restricts evidence and history to the configured input-byte budget, reports
omissions, and validates only citations actually sent to the model. The byte
budget is conservative, not a tokenizer guarantee. An unavailable model,
invalid response, or missing required credential degrades to evidence-only
guidance; no additional provider or retry is attempted. Enable knowledge
retrieval separately only after an approved read-only index has been mounted.
