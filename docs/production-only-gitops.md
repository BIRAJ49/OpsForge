# Production-only GitOps migration

**In use since 2026-12-25.** The repository variables select this mode, and
production promotions go through OpsForge-GitOps pull requests that the owner
merges by hand.

The owner has chosen one production environment and stopped the staging host. Do
not start staging or provision another EC2 instance. The existing production host,
persistent data, and public HTTPS domain must be preserved. The activation checks
below remain the reference for a new host or a rollback.

## Source release

The repository variable `ENABLE_PRODUCTION_ONLY_GITOPS=true` selects this mode.
Unset, the [staging release procedure](release-process.md) applies again.

- Feature/fix branches continue to target `dev` and must pass all existing CI
  and SonarQube gates. Promote `dev` directly to `main` via a reviewed **merge
  commit**, with the synthetic merge tree exactly equal to the source tree.
  Reconcile divergent main history into dev through a reviewed PR.
- The protected main release revalidates the exact merged PR, runs the existing
  tests and scans, publishes the original scanned artifacts to GHCR, and
  attests both immutable images. It records `production-candidate-<sha>-<attempt>`
  with source tree, release SHA and exact digests. This is a build receipt, not
  proof of deployment.
- The staging and SSM Compose deployment jobs are disabled in production-only
  mode. Keep the staging branch and stopped host until recovery/decommission
  approval; do not delete the data. The staging verification workflow is not a
  production release gate. Never enable both production writers.
- With `ENABLE_GITOPS_PRODUCTION_PROMOTION=true`, the separate protected
  production job opens a digest-only GitOps PR for the exact main source
  revision. It never merges the PR or directly mutates Kubernetes. Keep a
  human approval boundary in the production environment and require GitOps
  policy checks before merging; Argo CD reconciles the approved desired state.

## Existing-host activation checks

1. Read the configured production EC2/SSM status and host capacity (CPU, memory,
   disk and encrypted volume attachment). Check whether the existing instance
   can host K3s, Argo, PostgreSQL, Redis, ingress and bounded observability
   including rollout-surge capacity. Stop and ask the owner if capacity or costs
   would require a resize. Never assume the current host is the Terraform example.
2. Inspect current Compose service names, mount paths, database version, backup
   freshness, tunnel routing and registry authentication without exposing secrets.
   Prepare a consistent encrypted off-host database dump and verify a restore;
   retain the old Compose data/volume and a tested rollback procedure. No
   destructive cleanup, new infrastructure or DNS change is implied.
3. Prepare a production-only Argo bootstrap with platform components and the
   approved production overlay, not staging workloads. Review External Secrets,
   restricted AppProjects, namespace/network policy, database persistence,
   resource limits, secret rotation and migrations. Do not allow arbitrary
   tenant repository execution on the production app's host.
4. In a maintenance window, deploy production into an isolated namespace,
   restore and migrate the database, verify actual pod image IDs and readiness,
   validate login and core project paths, then change the existing HTTPS route.
   Preserve the old route and Compose stack for rollback until acceptance;
   account for writes and schema compatibility before reversing the database.
5. Enable the production-only source path after the GitOps repository's direct
   main provenance policy and human approval path are installed. Disable
   legacy deploy flags, ensure no in-progress staging/Compose writers, and
   promote a reviewed candidate. Record actual Argo and pod health, public
   origin readiness, and recovery evidence. Do not declare success from a Git
   merge or image publication alone.

No production conversion, server resize, data migration or new resource has
been performed by this source-only preparation.
