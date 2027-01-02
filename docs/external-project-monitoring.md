# External project monitoring

The user-facing **Operations → Monitoring** page accepts snapshots from a project deployed in a different Kubernetes cluster. This is separate from OpsForge's platform monitoring and its existing managed Argo/Prometheus integration. A reporter connection does not register a cluster for GitOps or grant OpsForge permissions to deploy, inspect secrets, read logs, or heal workloads. Owners can separately opt in to receive a bounded, self-reported log tail.

## Connect your cluster

1. Select the project on the Monitoring page, then **Connect your cluster**. The page shows a command and a new token. The token is shown only once.
2. Check the namespace. The page suggests the one in the generated files. Change it if the app runs somewhere else.
3. Run the command in a terminal where `kubectl` reaches the cluster, in Bash or zsh. On Windows, use WSL or Git Bash. It asks for the token: paste it and press Enter. That way the token is neither in the history of the terminal nor in the list of running programs. You need the right to create a Role in that namespace. The first report appears on the page soon after.

The command does two things. It saves the token and the address of OpsForge in a Secret, and it applies `https://YOUR_OPSFORGE/api/monitoring/reporter/NAMESPACE.yaml`. Everybody can read that file, because it holds no secret. It contains:

- a service account with a Role that allows one thing: to `list` pods and their metrics in this namespace. It cannot read Secrets or logs, and it cannot change anything.
- a ConfigMap with the program, [`backend/app/cluster_reporter.py`](../backend/app/cluster_reporter.py). It needs nothing but Python.
- a Deployment with one pod of the official image `python:3.12-alpine3.24`, pinned by its digest. It runs without root rights, with a read-only file system, and asks for 10m CPU and 32Mi memory.

The program reports every minute, and 30 seconds after a failed report. It does not count itself. CPU and memory stay empty when the cluster has no metrics server, and while a ready pod has no measurement yet. Its log says what is wrong: `kubectl -n NAMESPACE logs deployment/opsforge-reporter`.

To replace the token, select **Create new token** and run the new command. The running program picks the token up by itself. To stop, select **Disconnect reporter** and run the command that the page shows then. It removes everything that the first one created.

The cluster must reach OpsForge over HTTPS, and the nodes must be able to pull the image from Docker Hub. HTTP metrics and logs are not part of this program. They need the script below.

## Report by hand

1. Select **Connect your cluster** and open **Send reports with your own program**. Save the token securely; it is returned only when issued.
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

   Run against a deployed OpsForge release containing this functionality, not the previous production release. The script does not modify Kubernetes or provision infrastructure, and it installs nothing. A reporter can be run every 60 seconds using an approved existing scheduler; do not run it more often than every 30 seconds.
4. The connection card polls every 30 seconds and reports ready/total pods, current container restart counts, observed CPU cores, memory MiB and last receipt time. Terminating, completed and failed pods are excluded, for example evicted ones. CPU and memory add up the measured pods. A pod that waits or crashes often has no measurement, and then it is not in the sum. They are null, not measured zero, when nothing was measured or when a ready pod has no measurement. Restart counts are current totals for observed pods, not time-window rates or long-term counters. A report at least two minutes old is stale; current values are hidden. Rotate or revoke the credential from the page whenever access changes.

## API contract and security

- Authenticated project owners create/rotate or revoke a connection with POST/DELETE `/api/monitoring/projects/{project_id}/external-connection`. GET requires authorized project access. Administrative reads follow the existing authorization policy, but administrators cannot rotate other owners' credentials.
- POST `/api/monitoring/external/{project_id}/snapshots` accepts the project's separate bearer credential and at most 2048 bytes of numeric-only JSON. Example contract (illustrative values only): `{"pod_count":3,"ready_pods":2,"workload_count":2,"ready_workloads":1,"container_restarts":4,"cpu_cores":0.25,"memory_mib":128.5}`. `workload_count` is the number of Deployments, StatefulSets, DaemonSets and single pods that have a pod, without jobs, and `ready_workloads` the number of those with a ready pod. Both, CPU and memory are optional; all observations must be finite, nonnegative and bounded. The server timestamps receipt; the reporter cannot supply labels, timestamps, log text, a target URL, or another project's identity.
- A cryptographically random token is stored only as a SHA-256 digest and returned with no-store headers. Rotation/revocation invalidates the prior credential and clears the old snapshot; disabled monitoring and inactive/unverified owners cannot submit. Tokens cannot read the API or use deployment actions. Credential changes are audited without credentials. The reporter enforces HTTPS with normal certificate verification and refuses redirects.
- The database retains one fixed-size latest snapshot per project. An atomic conditional write enforces a minimum 30-second interval; `429` indicates a report was too frequent or the connection changed concurrently. There is no new external telemetry storage service.
- External reports are **self-reported**: a valid token proves possession of that project's credential, not the identity or state of a remote cluster. Never combine these readings with trusted Argo health, platform metrics, automatic incident creation, or healing verification. There is no historical log search and no remote GitOps. Those need separate implementation and live acceptance.

## Optional external log reporting

Select **External logs** on the connected project's Monitoring card, then explicitly enable log sharing. The owner must opt in after every token rotation. The same write-only telemetry token may submit a log tail; it cannot read log content. Administrative access follows existing project access rules, but only the owner can enable or disable sharing.

Use the existing reporter command with these additional arguments:

```sh
python3 scripts/report-project-telemetry.py \
  --api-base https://opsforge.birajadhikari49.com.np/api \
  --project-id PROJECT_ID \
  --context YOUR_READ_ONLY_CONTEXT \
  --namespace YOUR_PROJECT_NAMESPACE \
  --log-pod YOUR_POD_NAME \
  --log-container YOUR_CONTAINER_NAME \
  --log-minutes 15
```

Set the token using the same environment variable described above. The log mode sends only a selected pod/container tail; invoke the metric mode separately. Grant only namespace-scoped `get` on pods and `get` on pods/log for the approved workload. Optional `--previous` selects the previous container instance; optional `--log-minutes` accepts 5, 15 or 60. Nothing is installed or scheduled automatically.

- The log-report endpoint is POST `/api/monitoring/external/{project_id}/logs`. Each report has a pod, container, optional previous/truncated flags, and up to 50 timestamped messages of at most 1,000 characters, bounded by a 24 KiB request. Timestamps must be timezone-aware, no more than 65 minutes old or 5 minutes ahead of the server. The collector asks Kubernetes for at most 12 KiB and marks incomplete tails.
- Log sharing is disabled by default. The independent minimum reporting interval is 30 seconds. The viewer hides the tail after five minutes without a report. Only one latest redacted tail is stored per project; a new report overwrites it. Disable, rotate or revoke to clear the tail. Staleness alone does not physically delete stored data, and backups or database history may retain prior snapshots according to their own retention policies. This is not a guaranteed storage TTL.
- The reporter and server both apply best-effort whole-message secret redaction, including detected multiline private keys. Arbitrary sensitive data can evade redaction. Never enable sharing for workloads that log secrets, personal information or regulated data; avoid sending raw sensitive data at the source.
- No live streaming, historical storage, full namespace scraping, new logging infrastructure, automatic healing or verified incident evidence is provided. The reporter is self-reported and the latest tail is not a trusted cluster-health signal.

## Acceptance before production

Review database migration and deployment CI; test against an approved disposable workload on a user-controlled cluster with two distinct projects and scoped credentials. Verify real observations, a missing Metrics API, stale/offline reporting, credential rotation/revocation and cross-project rejection. Resource usage and report volume must be reviewed before scheduling reporters. No production changes are performed by the PR.
