# Project operations: GitOps and monitoring

## Objective

OpsForge should let a user generate configuration, register that project's desired Git state, deploy it, observe its health, and investigate or remediate failures without leaving the workspace. The existing file-generation AI remains separate; the chatbot can consume the same authorized operational APIs.

## Slice 1 — implemented in this branch

- GitOps registration from the selected project's linked GitHub repository, supporting the generated `k8s/` and `helm/` paths. The user confirms before starting automatic reconciliation.
- Argo CD application listings are filtered to the caller's projects. Project status, sync, refresh, registration updates, and history require matching the server-generated project ID, application name, and destination namespace. Updates and refresh use Kubernetes resource-version preconditions. Existing unlabeled applications cannot be claimed automatically.
- Refresh actually requests reconciliation; an absent application or deployment history is reported as such rather than manufacturing a pending history entry.
- `GET /api/monitoring/projects/{project_id}` returns the verified application's health, sync state, deployed revision, last sync, and namespaced resource health from Argo CD. The project selector refreshes every 30 seconds and never uses global/sample Prometheus metrics to fill project data. Monitoring can be disabled per project.
- The existing cluster overview remains separate for backwards compatibility. It is not a project's telemetry.

These changes are a code-level milestone, not proof of a successful live deployment. All integration tests use controlled fixtures rather than a running cluster.

### Read-only interface for the chatbot

The chatbot can obtain project status through the existing GitOps endpoints and the new project-monitoring endpoint. All requests must retain the authenticated user and the selected project ID. Treat missing, disabled, stale, and unavailable observations as distinct from healthy deployments. Do not let a language model supply an arbitrary namespace, query, application name, or authorization decision. Any future deployment or remediation action must be a separately authorized and audited operation with explicit user confirmation.

## Slice 2 — dedicated project scopes (implemented locally; staging gate outstanding)

- Newly created projects receive a server-generated immutable namespace and matching Argo CD application identity. A different environment requires a separate project. Renames preserve the deployment identity.
- The platform can provision the owned namespace and Pod Security labels, verify an operator-installed network policy, and provision resource quota and container defaults, then create an exact repository/destination AppProject. All ownership and policy checks fail closed. GitOps cannot create namespaces or change RBAC/network policies through tenant manifests.
- Generated deployment files, GitOps registration, monitoring, logs and non-admin namespace permissions use the same dedicated target. Old shared-namespace projects are preserved, cannot be newly registered or tenant-synced, and require an explicit migration plan. Legacy app health still has a read-only compatibility path; shared-namespace logs and Prometheus data are not shown to ordinary users.
- Global monitoring APIs and the cluster overview are admin-only. Project monitoring queries three fixed namespace-filtered PromQL series (CPU cores, memory MiB, container restarts) and displays firing namespace-labelled alerts. Unavailable or empty data remains explicit. The project logs API filters returned Loki streams and does not fall back to samples.
- Automated tests exercise distinct project scopes, immutable environment identity, disabled provisioning, foreign namespace refusal, narrow AppProject permissions, cross-account authorization, and telemetry/log filtering.

**Operator gate:** `PROJECT_NAMESPACE_PROVISIONING_ENABLED=false` is the default. `PROJECT_NAMESPACE_QUOTA` and `PROJECT_CONTAINER_LIMITS` must be supplied as explicit JSON objects with approved resource budgets. No quotas have been selected for real deployments. The backend has read-only NetworkPolicy access; an authorized operator must install the exact baseline from `network_policy_manifest(project)` before registration can succeed. Missing or altered policy blocks registration. Review staging capacity and costs with the owner before enabling this flag or applying RBAC. Do not automatically recreate or migrate existing shared-namespace workloads.

Before public tenant deployment, prove that the cluster's CNI enforces the default network policy, Pod Security admission works, Argo CD rejects disallowed namespaces/resource kinds, and tenants cannot use privileged workloads, service-account tokens, public Service types, overlapping ingress hosts, or other escape paths. Add operator-controlled DNS/ingress/egress rules, secret and image-pull credential handling, aggregate resource and namespace-count limits, and admission restrictions where needed. Verify Kubernetes/Argo server defaulting and quantity normalization against the fail-closed comparisons, plus real cross-account negative integration tests. Namespace separation alone is not a security guarantee.

## Slice 3 — deployment lifecycle (implemented locally; live gate outstanding)

- Registration first checks the linked GitHub repository using the authenticated user's token, resolves the configured branch to a real commit, and verifies the selected `k8s/` or `helm/` directory exists. Private repositories are intentionally blocked until a separate operator-controlled Argo repository-access check is available. A directory check does not establish successful manifest rendering or a deployable image.
- The GitOps and Monitoring pages distinguish the compared Git revision, the last successful Argo sync, workload health, and the latest operation result. Failure categories are derived from Argo's structured status, not exposed raw diagnostics. A completed sync does not mean workload health is good.
- Retry requires explicit confirmation and a registered isolated application with a failed, inactive operation. It requests synchronization of the latest desired Git state, rather than trying to rerun a stale Git revision. Concurrent active operations are rejected.
- Rollback preview uses only a fully identified SHA from successful Argo sync history whose source matches the application's current source. GitHub must confirm it is an ancestor of the tracked branch. The preview lists added, removed, and modified files in the registered directory. The confirmation binds the repository, branch, head and directory to the preview; a changed head/source requires another review.
- A confirmed rollback creates a new branch and GitHub pull request. The Git tree is verified to preserve all paths outside the selected deployment directory. There is no live-cluster rollback, direct tracked-branch write, force push, automatic merge, or claim that the proposed revision is healthy. Review image availability, immutable digests, data/schema compatibility, full diff and repository workflows before merging. A shared registered Git repository, active operation, missing/truncated tree, or unsupported source fails closed. If PR creation is rejected after branch creation, inspect the proposal branch before retrying; there is no automatic branch cleanup.
- The newly generated delivery workflow preserves manifest-only pushes/merges instead of automatically retagging their manifests. Existing repository workflows must be checked/upgraded separately; the application does not change them during rollback. Custom workflows may still overwrite a restoration. The manual image-tag control on the GitOps page still commits directly to the tracked branch, without a pull request, and does not verify image availability.
- `gitops_operations` (migration 0005) persists registration, sync, retry and rollback proposal requests before upstream mutation, including confirmed PR references and rejected/unconfirmed outcomes. It is an action ledger, not a deployment record. The UI displays this ledger separately from observed Argo history. Argo provides successful sync history plus its latest failed/running operation; long-term automatic-failure ingestion and registry/build evidence still need their own integration.

### Image and replica changes

- **Propose a change** on the Deployments and GitOps pages opens a pull request for one image tag or one Deployment's replica count. OpsForge finds the manifest itself and edits only the values that change, so comments and formatting stay as they are. The tracked branch and the running workloads are not touched.
- Scaling also sets the minimum of an autoscaler that targets the same Deployment, and refuses a count above the autoscaler's maximum. Helm charts, Kustomize directories, YAML aliases and unclear manifests are left for a manual change in GitHub. An image proposal does not check that the tag exists in the registry.
- Image, replica and rollback pull requests are listed as deployments (`change_summary` and `pull_request_url`, migration 0011). **Check rollout** follows each one: open, closed, merged and waiting for Argo CD, progressing, then healthy or failed. Only the exact merge commit, synced and healthy in Argo CD, counts as healthy. If a newer commit replaces it first, the record says so.
- Scale and rollback requests from [Healing actions](healing-actions.md) open the same pull requests and appear in the same list.
- Following a pull request uses the signed-in user's GitHub connection and stops if the project was linked to another repository in the meantime.

**Operator gate:** `GITOPS_ROLLBACK_ENABLED=false` by default. Before enabling or applying the database migration in staging, approve the resource budget and verify the GitHub token can create a review branch and PR without bypassing branch protection. Prove the generated workflow preserves a rollback merge, the restored manifests reconcile to healthy resources, and unrelated projects remain unaffected. No rollback PR has been created against a real repository during development.

## Slice 4 — extended project observability

Basic CPU, memory, restart, firing-alert and scoped log APIs are implemented in Slice 2. The workload availability slice adds read-only Kubernetes pod readiness, restart counts and Deployment/StatefulSet desired, ready and available replicas through `GET /api/monitoring/projects/{project_id}/workloads`. The namespace is verified before named API lists; no cluster-wide fallback or RBAC change is used. The first 200 items per kind are returned with an explicit truncation flag. Missing or failed observations are unavailable, not healthy. Remaining work includes application request/error/latency metrics where instrumentation exists, project-specific alert rules and incident/deployment/log cross-links. Mark uninstrumented metrics unavailable. Never substitute platform-wide or synthetic data in project charts.

## Staging acceptance gate

Use an approved disposable repository and staging target. Validate repository registration, image build, Argo CD reconciliation, actual healthy resources, a deliberately failing deployment, alert/log visibility, Git-based rollback and isolation from another project. Run the browser flows and integration tests on the packaged release. Review resource requirements and expected cloud costs before provisioning or changing any running environment. Do not promote to production until the gate passes.

## External project monitoring — reporter connection

A separate external reporter connection supports snapshots from a user's deployed Kubernetes namespace without requiring OpsForge to hold their kubeconfig or remote cluster permissions. Owner-managed write-only credentials, a bounded latest-snapshot API, stale status and a separate Monitoring card are described in [External project monitoring](external-project-monitoring.md). Reports are self-reported and cannot authorize remediation; external history, logs, trusted remote GitOps, and automated installation remain separate slices. The reporter connection is independent of the managed-cluster Prometheus path and does not activate new infrastructure.
