# External project application HTTP telemetry

**Operations → Monitoring → External deployment monitoring** displays three optional aggregate readings from the selected project's existing external reporter:

- HTTP requests per minute, derived from the rolling five-minute request counter rate.
- Percentage of observed HTTP responses that are 5xx, not a percentage of failed pods.
- p95 response latency in milliseconds, estimated from a classic duration histogram.

These values are self-reported, not verified runtime or GitOps health evidence. This feature keeps the latest observation only; no historical chart, automatic threshold, new database migration, new scraping infrastructure, or run-time remediation is enabled.

## Operator-controlled collection

Use the existing [external project reporter](external-project-monitoring.md) with its write-only token, scoped Kubernetes context and namespace. HTTP metrics are optional. If the deployed project already has instrumented HTTP metrics and an approved Prometheus service, the operator may use an existing local read-only tunnel to it. For example, in a separate terminal, with an approved context and service:

```sh
kubectl --context YOUR_APPROVED_CONTEXT --namespace YOUR_MONITORING_NAMESPACE \
  port-forward --address 127.0.0.1 service/YOUR_APPROVED_PROMETHEUS 19090:9090
```

The operator must already have permission to use that service and tunnel; this PR does not grant port-forward or cluster-wide permissions. Never expose the Prometheus port publicly. Configure the reporter in the terminal where you run its existing command:

```sh
export OPSFORGE_HTTP_PROMETHEUS_PORT=19090
# Run the existing report-project-telemetry.py command with your project token,
# approved API base, --project-id, --context and --namespace.
unset OPSFORGE_HTTP_PROMETHEUS_PORT
```

The script connects only to IPv4 loopback at that explicit port. It does not use proxies, follow redirects, send the OpsForge token to Prometheus, accept a remote target URL, provision an agent, or install a scheduler. The API receives only numeric aggregates in the existing authenticated snapshot. Workload metrics remain available if the optional Prometheus queries fail.

## Metric and scrape contract

The external operator must configure and verify an isolated read-only metrics source. Use the [instrumentation contract](project-http-metrics.md), including trusted discovery labels `namespace` and `opsforge_scope="project-http"` on both application metrics and scrape-health series (`up`), with `honor_labels: false`. Do not rely on app-supplied namespace or scope labels. An operator must ensure all approved instrumented targets are included, labels cannot be forged by workloads or remote writes, and all histogram buckets are compatible.

Each query is a fixed, namespace-scoped PromQL expression evaluated at the same instant. It requires at least one scoped target, all currently returned scoped targets up, their latest scrape-health samples less than 90 seconds old, and recent samples of the actual instrumented metric series used by the corresponding query. The query permits only one unlabeled aggregate and rejects partial/warning responses, missing, malformed, nonfinite, out-of-range, or mismatched evaluation-time samples. Individual metrics can be unavailable. The source contract and current target coverage must still be validated: healthy scrape targets alone do not prove every workload is instrumented or the measurements are complete.

- Requests are counted only for valid three-digit status codes. No 5xx series means zero failures only when a positive observed request total exists.
- A measured idle interval may report zero requests/minute; its error percentage and latency are unknown. A missing counter never becomes measured zero. The histogram may provide latency independently if the counter is unavailable.
- Duration uses the classic histogram with seconds-based bucket boundaries, converted to milliseconds; no raw labels, requests, traces, or service credentials are transmitted.
- The collector uses at most three bounded instant queries per report, each with a 5-second socket timeout and a 16 KiB response cap. Review existing resource availability and scrape cadence before scheduling. The existing minimum 30-second report interval and two-minute staleness limit remain unchanged.

## API

The existing POST `/api/monitoring/external/{project_id}/snapshots` accepts three optional numeric properties: `requests_per_minute` (0–1,000,000,000), `error_rate_percent` (0–100), and `p95_latency_ms` (0–3,600,000). Missing or unavailable readings are null; error percentage requires positive observed request traffic, and known idle traffic cannot have measured latency. The existing 2 KiB body limit and project-scoped credential authorization apply unchanged. A newer legacy snapshot clears older HTTP measurements rather than retaining stale numbers.

## Acceptance before production

On an approved controlled external workload, verify a known request rate, an intentional 5xx response stream, and a latency distribution against the actual metrics source. Test idle traffic, missing instrumentation, failed/stale targets and foreign namespace isolation. Validate the operator's label configuration and resource capacity before scheduling. No production infrastructure or workload is modified by this PR.
