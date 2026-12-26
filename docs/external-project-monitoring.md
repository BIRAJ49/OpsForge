# External project monitoring (first slice)

The user-facing **Operations → Monitoring** page accepts snapshots from a project deployed in a different Kubernetes cluster. This is separate from OpsForge's platform monitoring and its existing managed Argo/Prometheus integration. A reporter connection does not register a cluster for GitOps or grant OpsForge permissions to deploy, inspect secrets, read logs, or heal workloads.

## Connection and reporting

1. Select the project in the Monitoring page, then select **Connect external reporter**. Save the write-only credential securely; it is returned only when issued.
2. On a trusted operator machine that already has a read-only Kubernetes context, ensure it can list pods in the deployed project's namespace. Optional CPU and memory readings need permission to list pod metrics (`metrics.k8s.io`, `pods`) in the same namespace and a working Metrics API. No cluster-wide access, Secrets access, pod exec, or write verbs are necessary.
3. Run a single report using the script in this repository. Use your actual project ID, context and namespace. The token is read from the environment rather than the command line. For Bash or zsh:

   ```sh
   read -rs OPSFORGE_TELEMETRY_TOKEN
   export OPSFORGE_TELEMETRY_TOKEN
   python3 scripts/report-project-telemetry.py \
     --api-base https://opsforge.birajadhikari49.com.np/api \
     --project-id PROJECT_ID \
     --context YOUR_READ_ONLY_CONTEXT \
     --namespace YOUR_PROJECT_NAMESPACE
   unset OPSFORGE_TELEMETRY_TOKEN
   ```

   Run against a deployed OpsForge release containing this functionality, not the previous production release. The script does not modify Kubernetes, install an agent, or provision infrastructure. A reporter can be run every 60 seconds using an approved existing scheduler; do not run it more often than every 30 seconds.
4. The connection card polls every 30 seconds and reports ready/total pods, current container restart counts, observed CPU cores, memory MiB and last receipt time. Terminating and successfully completed pods are excluded. Missing or incomplete resource metrics are null, not measured zero. Restart counts are current totals for observed pods, not time-window rates or long-term counters. A report at least two minutes old is stale; current values are hidden. Rotate or revoke the credential from the page whenever access changes.

## API contract and security

- Authenticated project owners create/rotate or revoke a connection with POST/DELETE `/api/monitoring/projects/{project_id}/external-connection`. GET requires authorized project access. Administrative reads follow the existing authorization policy, but administrators cannot rotate other owners' credentials.
- POST `/api/monitoring/external/{project_id}/snapshots` accepts the project's separate bearer credential and at most 2048 bytes of numeric-only JSON. Example contract (illustrative values only): `{"pod_count":3,"ready_pods":2,"container_restarts":4,"cpu_cores":0.25,"memory_mib":128.5}`. CPU and memory are optional; all observations must be finite, nonnegative and bounded. The server timestamps receipt; the reporter cannot supply labels, timestamps, log text, a target URL, or another project's identity.
- A cryptographically random token is stored only as a SHA-256 digest and returned with no-store headers. Rotation/revocation invalidates the prior credential and clears the old snapshot; disabled monitoring and inactive/unverified owners cannot submit. Tokens cannot read the API or use deployment actions. Credential changes are audited without credentials. The reporter enforces HTTPS with normal certificate verification and refuses redirects.
- The database retains one fixed-size latest snapshot per project. An atomic conditional write enforces a minimum 30-second interval; `429` indicates a report was too frequent or the connection changed concurrently. There is no new external telemetry storage service.
- External reports are **self-reported**: a valid token proves possession of that project's credential, not the identity or state of a remote cluster. Never combine these readings with trusted Argo health, platform metrics, automatic incident creation, or healing verification. This first slice does not provide historical trend charts, external logs, external HTTP metrics, remote GitOps, or automated collector deployment. Those need separate implementation and live acceptance.

## Acceptance before production

Review database migration and deployment CI; test against an approved disposable workload on a user-controlled cluster with two distinct projects and scoped credentials. Verify real observations, a missing Metrics API, stale/offline reporting, credential rotation/revocation and cross-project rejection. Resource usage and report volume must be reviewed before scheduling reporters. No production changes are performed by the PR.
