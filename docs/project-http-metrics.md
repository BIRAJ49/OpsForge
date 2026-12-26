# Project application HTTP telemetry

OpsForge reads application-level HTTP telemetry separately from cluster and Kubernetes API-server metrics. `PROJECT_HTTP_METRICS_ENABLED=false` is the default; no new scraping, resource allocation, or tenant permissions are enabled by this change.

## Operator-owned instrumentation contract

- An authorized platform operator must configure Prometheus to scrape approved project application targets. Use a trusted Kubernetes discovery namespace and a target-level `opsforge_scope="project-http"` label with `honor_labels: false`. Prevent arbitrary tenant scrape definitions, remote-write input, or relabeling from claiming other namespaces or this trusted scope. Validate the actual ingested labels, including a malicious exporter that tries to supply a foreign namespace.
- Apps expose `opsforge_project_http_requests_total{status_code="200"}` (a monotonically increasing counter, with a three-digit HTTP status code) and a classic histogram `opsforge_project_http_request_duration_seconds_bucket{le="..."}` in seconds with consistent bucket bounds across the namespace. Do not put request paths, user IDs, credentials or unbounded labels into these metrics.
- Scope all queries to the verified project namespace and the trusted scrape label. Request rate uses the rolling five-minute rate in requests/minute; error rate is the proportion of 5xx responses among observed HTTP requests. Missing 5xx counters contribute zero only when the instrumented total exists. An idle interval gives no error percentage. p95 latency uses histogram buckets and is returned in milliseconds.
- The same 30-minute snapshot resolution and four-worker concurrency cap as resource telemetry is used. No synthetic or cluster-wide fallback is allowed. Empty, unavailable, uninstrumented, and disabled remain distinct from a measured zero. A single aggregate histogram assumes aligned buckets/semantics for all approved apps.
- Review scrape volume, cardinality, disk requirements, CPU and retention with the owner before configuring targets or enabling the feature. Prove a known request stream, 5xx response, latency distribution, scrape interruption, idle target and foreign-label isolation in staging before enabling publicly.

The monitoring page displays these series only from the selected project's snapshot. No deployment or scrape configuration is applied by this PR.

Externally deployed projects can optionally use the existing [external reporter HTTP metrics](external-project-http-metrics.md) instead. That path receives self-reported latest aggregates and does not grant OpsForge remote Prometheus access.
