# OpsForge

OpsForge is a DevOps workspace that turns project requirements or existing source
repositories into reviewable deployment files. It also provides project history,
GitHub publishing, GitOps integration, Kubernetes inspection, telemetry, incident
analysis, security scan records and controlled healing actions.

**Generating files is not deploying software.** Uploading a ZIP or importing a
GitHub repository reads and analyzes project metadata; it does not run its build,
install dependencies, execute repository scripts or trigger OpsForge's own CI.
Generated files need review before use.

## Start here

| Goal | Guide |
| --- | --- |
| Understand components, data flow and boundaries | [Architecture](docs/architecture.md) |
| Run the frontend | [Frontend development](frontend/README.md) |
| Run the backend, configure integrations or test the API | [Backend development](backend/README.md) |
| Find API methods and paths | [API reference](docs/api-reference.md) |
| Restart, scale or roll back a project's workload | [Healing actions](docs/healing-actions.md) |
| Get an email when an app goes down | [Email alerts](docs/email-alerts.md) |
| Scan a project's code, files or images | [Security scans](docs/security-scans.md) |
| Understand AI assistance, dataset collection and model evaluation | [AI and datasets](docs/ai-and-dataset.md) |
| Promote an OpsForge release | [Release and promotion procedure](docs/release-process.md) |
| Configure CI/security checks and protections | [GitHub rulesets](docs/github-rulesets.md) |
| Operate dedicated EC2 staging | [Staging GitOps](deploy/ec2-staging/README.md) |
| Solve a problem in production or restore the database | [Emergency guide](docs/production-runbook.md) |
| Look up the earlier Compose setup of production | [Production Compose](deploy/ec2-production/README.md) |
| Understand current vs target infrastructure | [Platform architecture](docs/production-platform.md), [GitOps roadmap](docs/gitops-production-roadmap.md) |
| Plan hardened K3s infrastructure | [Terraform](infra/terraform/README.md), [K3s recovery](docs/single-node-k3s-operations.md), [cost controls](docs/production-costs.md) |

The separate [OpsForge-GitOps repository](https://github.com/BIRAJ49/OpsForge-GitOps)
owns canonical Kubernetes desired state. The hardened K3s/Terraform platform is
a distinct target. Production runs the smaller `production-ec2` profile of that
repository on one EC2 server.

## Product capabilities

- Guest manual generation (three generations per guest usage identity); authenticated
  users have saved projects. Registration, email verification, login, password reset,
  refresh and logout are supported.
- Analyze ZIP uploads or GitHub repository archives: framework, roots, dependencies,
  scripts, ports, services, environment-variable names, existing/missing DevOps files
  and warnings. Review and adjust the project profile before generating.
- Generate selected Dockerfiles, Compose, GitHub Actions, Kubernetes, Helm, Argo CD,
  Terraform, security configuration, example environment files and documentation.
  Preview, copy, regenerate, download individual files, ZIP or PDF.
- Connect GitHub at the user level and select an existing destination branch or a new
  branch based on it. GitHub branch protection can reject a direct write. A generated
  workflow for an analyzed project is opt-in; it runs in the destination repository
  after the relevant GitHub event, not during analysis.
- Register and inspect tenant Argo CD applications; inspect allowed Kubernetes
  namespaces, resources, pod logs and events. Integrations require configured
  credentials and available infrastructure. A saved deployment/action record alone
  does not prove a workload changed.
- View Prometheus metrics and Loki logs when configured; explicit demo/fallback modes
  are not live measurements. Rule-based incident diagnosis and optional AI suggestions
  remain advisory. Local on-demand Trivy scanning is disabled by default; application
  release scanning is handled separately by CI.
- Admin workspace: users, projects, deployment/incident visibility, usage, audit logs
  and platform settings. The API enforces ownership and role checks.

## Application architecture

React 19 + Vite + Tailwind CSS frontend; FastAPI / Python 3.12 API; PostgreSQL 16,
SQLAlchemy and Alembic; Redis; GitHub/GHCR, Kubernetes, Argo CD, Prometheus/Loki
adapters. Nginx serves the built SPA and proxies `/api/` in container deployments.
Motion, Recharts and optional React Three Fiber are presentation layers; 3D status
is not a network topology. See [architecture](docs/architecture.md) for trust
boundaries and runtime differences.

## Local development

### Full stack with Docker Compose

Prerequisites: Docker with Compose, Git and enough disk space for images. From
the repository root, create local files **only if they do not already exist**:

```bash
test -f .env || cp .env.example .env
test -f backend/.env || cp backend/.env.example backend/.env
```

Set a unique, URL-safe hex `POSTGRES_PASSWORD` in the root `.env`. Set a unique
`JWT_SECRET_KEY` and `ADMIN_PASSWORD` in `backend/.env`. Keep the files private;
never commit credentials. Compose supplies the database and Redis connection
strings to the backend and runs the one-shot migration before the API.

```bash
docker compose config --quiet
docker compose up --build -d
docker compose ps
curl -fsS http://localhost/api/health/ready
```

Open http://localhost (default `OPSFORGE_HTTP_PORT=80`). If you change the public
port, set `FRONTEND_URL` and `CORS_ORIGINS` to the matching origin. The root Compose
API listens internally on port 8000; access it via the frontend's same-origin
`/api` proxy. For a directly exposed local API, use the
[backend-only Compose setup](backend/README.md). Stop with `docker compose stop`;
do not use `down -v` unless local data deletion is intentional.

### Separate frontend and API

See [backend/README.md](backend/README.md) to run the API on port 8000, then:

```bash
cd frontend
npm ci
npm run dev
```

Vite starts at http://localhost:5173. Follow [frontend/README.md](frontend/README.md)
for the API base URL, checks and route conventions.

## Release flow (OpsForge itself)

This is the flow in use, selected by `ENABLE_PRODUCTION_ONLY_GITOPS=true`:

```text
feature PR → dev → reviewed dev-to-main merge commit
           → build/scan once → publish and attest GHCR digests
           → bot opens a digest-only production PR in OpsForge-GitOps
           → the owner merges it by hand → Argo CD updates production
```

[Production-only GitOps](docs/production-only-gitops.md) has the details. Staging is
stopped. With the variable off, the longer staging flow applies:

```text
feature PR → dev → reviewed dev-to-staging merge commit
           → staging revalidation → build/scan once → publish and attest GHCR digests
           → reviewed GitOps staging PR → Argo CD reconciliation
           → read-only SSM verification + public probe → immutable release manifest
           → reviewed staging-to-main merge commit
           → verify exact tree, manifest and attestations
           → production SSM deployment of the same digests (when enabled)
```

The source repo's required check is **CI and security gate**. The application
workflows are event-driven (PRs, protected branch pushes and manual dispatch);
they are not run on user project uploads. Production never rebuilds a staging
image. Use [the promotion procedure](docs/release-process.md) to handle failed
checks, expired manifests, Cloudflare challenges and history synchronization.

## Environments and operational truth

| Environment | Delivery/runtime |
| --- | --- |
| Local | Docker Compose or separate Python/Vite processes |
| Dedicated staging (stopped) | Lean single-node EC2 K3s + Argo CD; isolated PostgreSQL/Redis; Cloudflare staging tunnel |
| Production | Single-node EC2 K3s + Argo CD, reconciled from OpsForge-GitOps; the earlier Docker Compose deployment is switched off |
| Hardened target | Reviewed Terraform, retained encrypted EBS, K3s GitOps, off-host backup and recovery; not automatically activated by source merges |
| AI dataset collector | Independent EC2 process that writes screened dataset patches to Google Drive; not an OpsForge application deployment |

Configured application hostnames: [production](https://opsforge.birajadhikari49.com.np)
and [staging](https://opsforge-staging.birajadhikari49.com.np). These are expected
routes, not proof of uptime. Instances can be intentionally stopped. Verify the
correct AWS account/region and current readiness before claiming either is live.
Never start an unrelated cluster or the dataset collector to deploy the app.

## Screenshots

Historical UI examples, not a guarantee of the current deployed layout or data:

| | |
| --- | --- |
| ![Landing page](screenshoot/01-landing.png) | ![Authentication](screenshoot/02-login.png) |
| ![User dashboard](screenshoot/03-user-dashboard.png) | ![Manual generation](screenshoot/04-create-project.png) |
| ![Project analysis](screenshoot/05-project-analysis.png) | ![Generated files](screenshoot/06-generated-files.png) |
| ![File preview](screenshoot/07-file-preview.png) | ![Earlier CI/CD run](screenshoot/08-github-actions-cd.png) |

## Security and limitations

Never commit `.env`, OAuth/PAT values, kubeconfigs, backups, Terraform state or
model credentials. File analysis and masking are defense-in-depth, not a proof
that uploaded source or generated output is safe. The user workload environment
must not be treated as a production isolation boundary without dedicated
credentials, policies and validation. The single-node environments are non-HA;
production-grade availability, recovery evidence, independently reviewable
promotion, external secrets and tighter cluster RBAC remain explicit engineering
requirements. See [platform roadmap](docs/gitops-production-roadmap.md).
