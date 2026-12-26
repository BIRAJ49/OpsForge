# Project pod log inspection

The Operations → Logs page offers two explicitly separate sources:

- **Loki logs**: the existing namespace-scoped aggregated log query. A configured, healthy collector and Loki service are prerequisites.
- **Pod logs**: an on-demand, read-only Kubernetes API tail from the selected managed project's verified namespace. This path does not require Loki, a new EC2 instance, a log storage service, or deployment mutation.

Choose the project, pod and application or init container. Select a 5-, 15-, or 60-minute lookback, optionally request the previous terminated container instance, then load the tail. Filter the returned lines locally. Tail limits are 200 lines in the UI (API maximum 500), 64 KiB and an eight-second read timeout; the inventory is capped at the first 100 pods. A limit, malformed timestamp, or truncation can make the observation incomplete. Empty, disabled, unconnected and unavailable remain distinct. There is no automatic polling or cross-source fallback.

## Security and operator prerequisites

- The API resolves the authenticated user's project before verifying the stored Kubernetes namespace ownership/security labels. It accepts pod/container names and bounded controls, never an arbitrary namespace, cluster URL, kubeconfig, or shell command. It confirms the exact pod and container are in the verified namespace before requesting logs.
- The existing operator-managed Kubernetes identity needs read access to that namespace: verify namespace, list/get pods, and get `pods/log`. No secrets, exec, writes, cluster-wide pod listing or new RBAC changes are introduced by this PR. In production, the lean OpsForge backend must be separately granted an approved read-only connection if it is not already configured. Do not grant cluster-wide write permissions.
- Raw logs are not persisted or sent to OpsMind. Known credential patterns and private-key blocks are redacted before API output; arbitrary secrets and truncated credential fragments cannot be guaranteed detectable. Applications must avoid logging credentials or sensitive personal data. Responses use no-store caching; errors are sanitized.
- A previous log tail may not exist after a pod is recreated or logs rotate. It remains unavailable rather than inventing history. External user-operated clusters require their separate authorized reporter log integration. The existing external metrics connection only carries numeric snapshots and cannot yet send logs.

## Production acceptance

After an approved deployment, select an existing authorized test project and verify a known log line, a credential-redacted line, current and previous container instances, namespace isolation against a second project, and behavior with an unavailable cluster or missing `pods/log` permission. Review expected request volume and the exact read-only permissions before enabling access on production. No collector, cloud resources, staging environment, or production changes are performed by this PR.
