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

## Slice 3 — full deployment lifecycle

- Verify linked repository, revision, manifest path and private repository access before registration.
- Display Git/registry/build evidence, Argo resource reconciliation states, drift, and failure reason. Record an actual observed deployed revision instead of just recording a deployment request.
- Provide a Git-based rollback that commits a verified prior image digest or reverts a known deployment commit, then observes reconciliation. Avoid live-cluster rollback that conflicts with an active Git source of truth.
- Provide retry semantics, deployment history, audit trails and explicit approval for destructive actions.

## Slice 4 — extended project observability

Basic CPU, memory, restart, firing-alert and scoped log APIs are implemented in Slice 2. Next add workload availability, application request/error/latency metrics where instrumentation exists, project-specific alert rules and incident/deployment/log cross-links. Mark uninstrumented metrics unavailable. Never substitute platform-wide or synthetic data in project charts.

## Staging acceptance gate

Use an approved disposable repository and staging target. Validate repository registration, image build, Argo CD reconciliation, actual healthy resources, a deliberately failing deployment, alert/log visibility, Git-based rollback and isolation from another project. Run the browser flows and integration tests on the packaged release. Review resource requirements and expected cloud costs before provisioning or changing any running environment. Do not promote to production until the gate passes.
