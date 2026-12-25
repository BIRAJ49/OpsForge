# Platform architecture: current EC2 path and hardened target

OpsForge deliberately separates **current release delivery** from the
**hardened single-node GitOps target**. Neither is highly available. Do not use a
future architecture diagram as evidence of provisioned resources or a
successful rollout.

## Current delivery

```mermaid
flowchart LR
  Dev[Feature PR to dev] --> Stage[Reviewed dev to staging merge]
  Stage --> Build[Build scan and attest exact images]
  Build --> Registry[GHCR immutable digests]
  Build --> GitOps[Policy-gated staging PR in OpsForge-GitOps]
  GitOps --> Argo[Argo CD on dedicated staging EC2 K3s]
  Registry --> Argo
  Argo --> Verify[Read-only SSM verifier and public edge probe]
  Verify --> Gate[Staging release manifest and main PR]
  Gate --> Prod[Protected production job and SSM]
  Registry --> Prod
  Prod --> Compose[Separate production EC2 Compose]
  Compose --> DB[(Production PostgreSQL and Redis)]
  Compose --> Backup[S3 pre-release database dump]
  Edge[Cloudflare HTTPS edge] --> Argo
  Edge --> Compose
```

- Dedicated staging: lean K3s/Argo CD profile, separate PostgreSQL/Redis,
  isolated config/credentials; staging-only Cloudflare tunnel routes traffic.
  The source release opens and merges a digest-only staging GitOps PR and verifies actual
  reconciliation, not an imperative deploy. The full observability/ESO
  stack is not presumed present on the lean host.
- Existing production: EC2 Docker Compose with migration service and
  root-owned host config. The source `main` promotion can invoke the scoped
  production SSM document when enabled, which backs up PostgreSQL and deploys
  the tested staging pair without rebuilding. This is not Argo CD production.
- Both environments are non-HA and may be stopped. Public URLs are configured
  destinations, not evidence of availability:
  [staging](https://opsforge-staging.birajadhikari49.com.np),
  [production](https://opsforge.birajadhikari49.com.np). Use readiness and AWS
  status in the actual account/region before reporting uptime.
- The independent dataset collector is not part of the app runtime; staging
  and production do not need to be started for collection.

See [release procedure](release-process.md), [staging](../deploy/ec2-staging/README.md),
[production](../deploy/ec2-production/README.md) and [recovery](production-runbook.md).
Feature flags and GitHub environment approvals determine whether an actual
deployment happens.

## Hardened cost-constrained target (not automatic)

The [Terraform root](../infra/terraform/README.md) provisions a reviewed
single-node platform with retained encrypted EBS, pinned K3s with embedded etcd,
SSM access, backup identities, S3 KMS and cross-Region replication, AWS Backup,
budget and alerts. The separate GitOps repository contains a fuller multi-environment
desired-state architecture, AppProjects, ingress, secrets, observability,
migration and digest overlays. Keep the preserved `deploy/k8s/` tree in the
application repo only for compatibility until a verified non-cascading handoff;
do not use it as a current release target.

The [activation and restore runbook](single-node-k3s-operations.md) specifies
required controls, including the six-hour logical/etcd backup objective,
24-hour recovery-point objective and two-hour restore objective. These are
targets requiring measured drills, not an SLA or a statement that the current
lean staging or Compose production host meets them. Administrative endpoints
(Grafana/Argo CD) require access control if exposed; PostgreSQL, Redis, metrics,
Loki and the Kubernetes API must remain internal.

## Future availability and security

A single EC2 node and Availability Zone cannot tolerate host/AZ failure.
Increasing instance size improves capacity only. EKS/multi-AZ nodes, managed
PostgreSQL/Redis, workload identity, an external secret store, off-node telemetry
and independently monitored restoration are the recommended future path.
Tenant isolation and namespace-scoped operations remain explicit engineering
work. See [GitOps roadmap](gitops-production-roadmap.md).

## Release and infrastructure security

Application PRs and staging releases enforce CI/security, dependency, source
and exact-image scans. Image publication verifies the exact scanned archive and
attaches SBOM/provenance; main never rebuilds it. On-demand Trivy is disabled
for production API images. Terraform plans/applies require separately reviewed
operator credentials and exact-plan approval; application CI only performs
credential-free configuration checks, apart from the explicitly scoped
staging/production SSM roles. See [GitHub configuration](github-rulesets.md).

GitHub Actions has no scheduled uptime check. Use external monitoring and an
alert receiver outside the host; do not substitute historical CI screenshots
for operational evidence.
