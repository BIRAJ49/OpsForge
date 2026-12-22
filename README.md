# OpsForge

OpsForge is a DevOps dashboard for creating or uploading projects, checking the stack, generating deployment files, pushing them to GitHub, deploying with Argo CD, and keeping an eye on Kubernetes, logs, scans, and incidents.

Legacy deployment endpoint (the current single-node target may be intentionally
stopped and is not the production-grade target described below):

```text
https://opsforge.birajadhikari49.com.np
```

## What Is Completed

- Authentication with user and admin roles
- Manual DevOps project generation
- Project upload and GitHub repository analysis
- Project recommendations from rules, with AI assistance when configured
- Secret masking during project analysis
- Docker, Compose, Kubernetes, Helm, Argo CD, GitHub Actions, Terraform, Trivy, and README file generation
- Generated file preview, copy, regenerate, individual download, and ZIP download
- GitHub OAuth connection and generated file push
- OpsForge deployment on EC2 with K3s
- Argo CD GitOps application registration and sync
- Kubernetes pods, services, events, logs, and incident data in the dashboard
- Prometheus, Grafana, and Loki installed for observability
- Trivy image security scanning
- Incident suggestions from rules, with AI assistance when configured
- Healing action request and execution flow
- Admin dashboard for user management, project visibility, usage, and audit logs
- GitHub Actions workflow for OpsForge image builds and deployment
- Custom domain and HTTPS using cert-manager and Let's Encrypt

The feature list above describes implemented application capabilities and the
legacy K3s deployment. The production delivery architecture is implemented in
this working tree and in the separate `BIRAJ49/OpsForge-GitOps` repository, but
it is not active until the documented repository settings, secrets, first new
release, and Argo CD cutover have been completed.

## Dashboard interaction system

- User and admin workspaces share the same navigation, typography, metrics, responsive tables and dashboard surface styles. Use Ctrl/Cmd+K to navigate to permitted pages; the desktop sidebar can also be collapsed.
- Motion (Framer Motion) animates small metric transitions and respects the reduced-motion preference. Existing Recharts charts still present the actual operational series.
- Kubernetes includes a namespace-filtered 2D workload inventory and optional, lazy-loaded Three.js / React Three Fiber 3D status grid. The 3D view renders on demand and the 2D inventory remains usable without WebGL. It is not a network topology.
- Operational views distinguish samples, loading states, unavailable results, and connected data. Deployment events are drawn from saved deployments instead of a hard-coded timeline.

## Screenshots

### Landing Page

OpsForge is deployed behind HTTPS and shows the main user flows: file generation, GitOps deployment, monitoring, scanning, and incident handling.

![OpsForge landing page](screenshoot/01-landing.png)

### Login

The app supports separate user and admin accounts.

![OpsForge login page](screenshoot/02-login.png)

### User Dashboard

Users can create projects, upload existing code, and open their saved work from the dashboard.

![OpsForge user dashboard](screenshoot/03-user-dashboard.png)

### Manual Project Generation

Users choose a category, difficulty level, and requirements before generating files.

![OpsForge create project page](screenshoot/04-create-project.png)

### AI Project Analyzer

Uploaded projects are analyzed as metadata. OpsForge detects stack details, ports, package managers, existing DevOps files, missing files, security warnings, and next steps. Neither upload nor generation executes project code or invokes CI. GitHub Actions generation is optional for uploaded projects; the generated workflow runs in the destination repository, and publishing is restricted to that repository’s default branch.

![OpsForge project analysis result](screenshoot/05-project-analysis.png)

### Generated DevOps Files

OpsForge generates Docker, CI/CD, Kubernetes, Helm, Argo CD, Terraform, Trivy, env example, and deployment docs.

![OpsForge generated files](screenshoot/06-generated-files.png)

### File Preview

Each generated file has an isolated preview page with copy and download actions.

![OpsForge generated file preview](screenshoot/07-file-preview.png)

### GitHub Actions CI/CD

OpsForge includes a GitHub Actions pipeline that tests the application, builds each image once, approves the exact image archives through one centralized security gate, publishes only those archives to GHCR with SBOMs and attestations, and opens a reviewed digest-only GitOps promotion pull request.

![OpsForge GitHub Actions CI/CD deployment](screenshoot/08-github-actions-cd.png)

## Core Workflow

```text
User creates or uploads a project
        ↓
OpsForge analyzes the stack and requirements
        ↓
OpsForge generates DevOps files
        ↓
User previews, copies, downloads, or regenerates files
        ↓
User pushes files to GitHub through GitHub OAuth
        ↓
GitHub Actions in the user’s repository builds and publishes container images (if a workflow is selected)
        ↓
Argo CD syncs Kubernetes manifests from Git
        ↓
OpsForge shows Kubernetes, logs, security, incidents, and healing actions
```

## CI/CD

**EC2 release flow:** feature branches → `dev` → `staging` → `main`. Deploy and manually validate staging before promoting the exact signed image digests to production. See [the EC2 staging promotion guide](deploy/ec2-staging/README.md).

OpsForge has a GitHub Actions workflow for this repo:

- Runs backend tests
- Builds the frontend
- Builds backend and frontend images once in an unprivileged job
- Runs dependency, SonarQube, secret, IaC, and container scanning behind one fail-closed `CI and security gate`
- Passes immutable artifact IDs, SHA-256 checksums, and SBOMs in a verified release bundle
- Pushes only the scanned image archives to GitHub Container Registry; release never rebuilds
- Publishes commit-SHA images and promotes immutable digests
- Generates CycloneDX SBOMs and build attestations
- Opens or updates a reviewed staging-only GitOps promotion pull request

Workflow file:

```text
.github/workflows/pr-check.yml
.github/workflows/build.yml
```

Images:

```text
ghcr.io/biraj49/opsforge-backend:<commit-sha>
ghcr.io/biraj49/opsforge-frontend:<commit-sha>
```

The release workflow never writes application state directly to the cluster. It pushes verified images to GHCR and can open a digest-only staging pull request in the dedicated GitOps repository; Argo CD reconciles merged Git state. Production requires a later, reviewed promotion of the same digest. GitHub Actions does not run scheduled scanners or uptime checks; use independent synthetic monitoring for production availability.

## GitOps And Kubernetes

The legacy deployment runs on EC2 using K3s and Nginx Ingress. The canonical
OpsForge desired state now lives in `BIRAJ49/OpsForge-GitOps` under
`applications/opsforge`; Argo CD, rather than this application's API or GitHub
Actions, is the normal deployment authority.

Completed capabilities:

- Argo CD application creation from OpsForge
- Application sync status tracking
- Kubernetes resource visibility
- Pod logs and events
- Namespace separation for platform and user apps
- Basic self-healing actions such as restart requests and execution

## Observability

The cluster includes:

- Prometheus for metrics
- Grafana for dashboards
- Loki and Grafana Alloy for logs

OpsForge also has monitoring pages for cluster metrics and workload data.

## Security Scanning

The GitHub Actions `CI and security gate` centralizes dependency, SonarQube,
workflow, secret, IaC, and exact-image scanning. Main releases repeat the
checks, create validated CycloneDX SBOMs, and publish only the scanned image
archives. The production backend does not embed Trivy; its optional synchronous
scan endpoint is disabled until it can run in an isolated worker.

## Incident Analysis And Healing

OpsForge detects unhealthy Kubernetes workloads and suggests fixes using rules, with AI assistance when configured. Users can create incidents and request restarts. Admin approval is used for risky actions.

## Admin Dashboard

The admin dashboard is intentionally separated from normal user project creation flows.

Admins can:

- View platform overview
- View users
- Disable users
- View user-created projects
- Review system usage
- Review audit logs

Admins use the admin area instead of the normal project creation and upload flow.

## Audit Logs

OpsForge records important actions:

- User login/logout
- Project creation and deletion
- Project upload and analysis
- File generation
- GitHub connection and file push
- GitOps registration and sync
- Security scan
- Incident analysis
- Healing action request, approval, and execution
- Admin user actions

## Tech Stack

Frontend:

- React
- Vite
- Tailwind CSS
- Lucide icons

Backend:

- FastAPI
- SQLAlchemy
- Alembic
- PostgreSQL
- Redis

DevOps:

- Docker
- GitHub Actions
- GitHub Container Registry
- Kubernetes / K3s
- Argo CD
- Nginx Ingress
- cert-manager
- Let's Encrypt
- Prometheus
- Grafana
- Loki
- Trivy

## Local Development

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend runs at:

```text
http://localhost:5173
```

### Backend

```bash
cd backend
cp .env.example .env
```

Set `POSTGRES_PASSWORD` in `backend/.env` to a unique password, then run
`docker compose up --build` from `backend/`. For the full stack, copy the root
`.env.example` to `.env` and set `POSTGRES_PASSWORD` there. Keep
`backend/.env` for the backend settings, then run the same command from the
repository root.

Backend API runs at:

```text
http://localhost:8000/api
```

For local non-Docker backend development, see:

```text
backend/README.md
```

## Deployment

OpsForge is deployed on EC2 with K3s.

Platform namespace:

```text
opsforge-system
```

The application-repository resources below are a temporary compatibility copy
for the existing root and must not receive new releases:

```text
deploy/k8s/opsforge/
```

Emergency restarts create runtime drift and are not a release mechanism. Normal rollback or redeployment is a reviewed Git revert or digest change in the GitOps repository. If an operator performs an emergency restart, record it and verify that Argo CD returns the application to `Synced` and `Healthy`:

```bash
kubectl rollout restart deployment/opsforge-backend -n opsforge-system
kubectl rollout restart deployment/opsforge-frontend -n opsforge-system
```

Check rollout status:

```bash
kubectl rollout status deployment/opsforge-backend -n opsforge-system
kubectl rollout status deployment/opsforge-frontend -n opsforge-system
```

## Environment Variables

Use `.env.example` files as references. Real secrets should not be committed.

Important backend values include:

```text
DATABASE_URL
REDIS_URL
JWT_SECRET_KEY
ADMIN_EMAIL
ADMIN_PASSWORD
GITHUB_OAUTH_CLIENT_ID
GITHUB_OAUTH_CLIENT_SECRET
OPENROUTER_API_KEY
RESEND_API_KEY
SMTP_FROM_EMAIL
```

## Remaining Work

- Merge and protect both repositories with the exact required aggregate checks,
  CODEOWNER review, stale-review dismissal, resolved conversations, and no
  administrator bypass.
- Configure SonarQube, the repository-scoped GitHub App, private GHCR read
  access, AWS Secrets Manager values, workload identity, and Argo private-repo
  credentials; disable the external GitGuardian PR check if one visible gate is
  required.
- Produce the first new scanned/attested release, validate it in staging, and
  promote the exact digests through a reviewed production GitOps PR.
- Perform the documented non-cascading Argo ownership/data cutover. Only then
  remove the legacy `deploy/k8s` and GitOps `production/` compatibility trees.
- Replace or explicitly accept the stopped single-node, local-storage platform;
  a genuine production target needs multi-zone compute, managed PostgreSQL and
  Redis, off-node telemetry, and tested backup/restore.
- Remove routine direct Argo/Kubernetes mutation from the dashboard and harden
  generated delivery templates before treating user-generated workloads as
  trusted production artifacts.

## Project Summary

OpsForge brings the main project operations into one place: analysis, file generation, GitHub push, image delivery, GitOps deployment, Kubernetes visibility, security scans, incident review, and controlled healing actions.
