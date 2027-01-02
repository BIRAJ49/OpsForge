# OpsForge architecture and trust boundaries

This describes the application repository's implemented interfaces, not a claim
that every integration is configured or that a deployment is available.

## System context

```mermaid
flowchart LR
  U[User / admin / guest] --> UI[React browser workspace]
  UI --> F[Nginx SPA and API proxy]
  F --> API[FastAPI]
  API --> DB[(PostgreSQL)]
  API --> Redis[(Redis configured)]
  API --> Analyzer[Static project analyzer]
  Analyzer --> Generator[Deterministic file templates]
  Generator -. optional refinement .-> Model[OpenRouter or self-hosted inference]
  API --> GH[User GitHub repositories and GHCR]
  API --> Argo[Configured tenant Argo CD]
  API --> K8s[Configured Kubernetes API]
  API --> Metrics[Prometheus]
  API --> Logs[Loki]
  CI[OpsForge source CI] --> Registry[GHCR verified images]
  Registry --> Staging[Dedicated staging K3s]
  Registry --> Prod[Production Compose via verified promotion]
  GitOps[Separate OpsForge-GitOps repo] --> Staging
```

The two GitHub domains are intentionally different: OpsForge as a product has its
own protected delivery workflow; generated customer/project files belong to
the selected user's repository. The web API does not decide which OpsForge
application images are promoted to production.

## Components

| Component | Implementation and responsibility |
| --- | --- |
| Browser | `frontend/src/App.jsx`, page and UI components, Axios API client, role-specific navigation. Guest generation stores local output in the browser. |
| HTTP/API | `backend/app/main.py` registers routers, CORS, security headers/request IDs, error envelopes, database readiness and Prometheus metrics. |
| Auth/authorization | `core/permissions.py`, `services/auth_service.py`: JWT access, DB-backed refresh that ends a login when its token is used twice, active/verified user checks, project ownership, admin checks, in-memory rate limiting. |
| Persistence | Models/SQLAlchemy, Alembic schema history. PostgreSQL stores users, projects, analysis, generated files, integrations, deployments, incidents and audits. |
| Analyzer | ZIP/HTTPS GitHub archive fetch, bounded extraction, stack detector, secret scanner, recommendations, profile construction. No repository code is executed. |
| Generator | Manual `generator_service.py` and analysis `generate_from_analysis_service.py`; selected artifacts and per-file regeneration. A project from the generate page keeps its template and depth, and gets the same files as a guest with that choice; a project without a depth gets every file. A repository with several backends gets files for one of them; the analysis keeps a setup for each (`backend_choice_service.py`), and the page changes which one is used. A Node app in an npm, Yarn or pnpm workspace is built from the folder of the workspace (`workspace_service.py`). The pods run without root, as the user of the generated Dockerfile. When a project keeps its own Dockerfile, OpsForge does not know its user or port, so the manifests leave those settings out. Optional AI refinement is bounded/sanitized. |
| External adapters | User GitHub publishing, GHCR, Argo CD, Kubernetes, Prometheus and Loki; behavior is explicit when credentials or services are unavailable. |
| Operational logic | Saved deployment/incident/scan records, controlled healing requests, safe recommendations, selected Kubernetes mutations when configured. |
| Platform delivery | Separate GitHub Actions pipelines, GHCR, staging GitOps PR, read-only SSM verification, production SSM Compose promotion. |

Redis is configured in Compose/manifests; do not infer durable queueing or
distributed rate limiting from its presence. The application currently uses
synchronous calls and bounded AI thread-pool work rather than a general
background model-training or deployment worker.

## Project flow

1. Manual generator or authenticated project upload/import.
2. Static scan of bounded repository content and metadata; detect stack,
   service roots, commands, ports, environment variable names, existing DevOps
   files and warnings. Build an editable profile; unknown metadata must be
   reviewed instead of assumed.
3. Select generated artifact types. Deterministic templates are the baseline;
   optional model output is normalized and rejected/falls back when invalid.
4. Persist one-file content and paths in PostgreSQL; preview, regenerate,
   download ZIP/PDF or push via the authorized user's GitHub connection.
5. Choose target repository and existing base/destination or new branch.
   Review the commit, open a PR as appropriate and honor repository protection.
   If the optional generated workflow is selected, it runs in that repository
   on its configured triggers and may update generated deployment manifests.
6. User workload integration can register an Argo CD application and inspect
   Kubernetes resources, telemetry and incidents when connected. A pending
   deployment or recorded action is not proof of a running workload.

## Security and data handling

- Browser authorization is not sufficient: backend routes require the active,
  verified user and enforce project ownership or role checks. Namespace filtering
  restricts operational reads; admins have broader visibility. A shared cluster
  API identity does not create strong isolation from malicious tenants.
- The uploader rejects traversal, leaves out symbolic links and applies configurable limits.
  Masking reduces leaked secret values but is not a substitute for independent
  source/output inspection. Never send real credentials to inference services.
- User OAuth/PAT and service integration values are masked in API status and
  encrypted in the database. The key is derived from `JWT_SECRET_KEY`, which is
  never stored there. Credential rotation remains hardening work.
- GitHub OAuth callback is state-based; service-to-service and user permissions
  are different scopes. The release GitHub App is limited to the GitOps
  repository; AWS OIDC jobs are environment-specific.
- The API exposes live Kubernetes read paths and selected mutations. Incident
  suggestions are not executable approvals; production action approval and
  operator/GitOps policy are still required. Routine OpsForge releases do not
  use API-triggered tenant mutation.
- Production image construction excludes Trivy; the source CI pipeline scans
  dependencies, source, configuration and verified exact image archives.
  The optional local scan route is disabled unless configured intentionally.

## Deployment models

[Production-only GitOps](production-only-gitops.md) is the release flow in use:
Argo CD reconciles production from the OpsForge-GitOps repository, and the earlier
[Compose deployment](../deploy/ec2-production/README.md) is switched off. The longer
[release procedure](release-process.md) runs through
[dedicated staging](../deploy/ec2-staging/README.md), a lean single-node K3s/Argo CD
host with its own database, credentials and tunnel, which is stopped. Both hosts are
non-HA; neither should be confused with the independent AI dataset
collector or the proposed hardened K3s platform. The [platform guide](production-platform.md)
and [roadmap](gitops-production-roadmap.md) distinguish those designs.

## Known gaps and non-goals

- No automatic project build/security CI when a user uploads a repository.
- No guarantee that generated code or model answers build or deploy; review them.
- OpsMind answers questions about a project but cannot change anything. It needs
  a connected model and has no approved knowledge documents yet; see
  [OpsMind architecture](chatbot-architecture.md).
- Synchronous on-demand scans, direct workload mutation, credential-at-rest
  protection, strict tenant isolation and multi-AZ availability need further
  design before deploying untrusted customer workloads.
- Mock/fallback telemetry and Kubernetes API server metrics must not be passed
  off as application SLO evidence. Confirm actual operating modes and probes.
- Dataset collection and fine-tuning are separate processes; see
  [AI and datasets](ai-and-dataset.md).
