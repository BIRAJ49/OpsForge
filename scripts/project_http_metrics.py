"""Read bounded aggregate HTTP telemetry from an operator-owned loopback Prometheus."""

import json
import math
import time
from http.client import HTTPException
from urllib.parse import urlencode

MAX_RESPONSE_BYTES = 16 * 1024
QUERY_TIMEOUT_SECONDS = 5
METRIC_LIMITS = {
    "requests_per_minute": 1_000_000_000,
    "error_rate_percent": 100,
    "p95_latency_ms": 3_600_000,
}


def queries(namespace: str) -> dict[str, str]:
    # Discovery, not application labels, must establish both scope labels.
    selector = f'namespace={json.dumps(namespace)},opsforge_scope="project-http"'
    counters = "opsforge_project_http_requests_total"
    valid_counters = f'{counters}{{{selector},status_code=~"[1-5][0-9][0-9]"}}'
    total = f"sum(rate({valid_counters}[5m]))"
    failures = f'sum(rate({counters}{{{selector},status_code=~"5[0-9][0-9]"}}[5m]))'
    buckets = f"opsforge_project_http_request_duration_seconds_bucket{{{selector}}}"
    # A failing/missing or old scrape is not a measured zero. Gate every aggregate
    # on current target health, including a recent successful scrape in this scope.
    targets = f"up{{{selector}}}"
    gate = f"(min({targets}) == 1) and (min(timestamp({targets})) > time() - 90)"
    expressions = {
        "requests_per_minute": f"60 * {total}",
        "error_rate_percent": f"100 * ({failures} or 0 * {total}) / ({total} > 0)",
        "p95_latency_ms": f"1000 * histogram_quantile(0.95, sum by (le) (rate({buckets}[5m])))",
    }
    return {
        name: _gate_query(
            expression, gate, buckets if name == "p95_latency_ms" else valid_counters
        )
        for name, expression in expressions.items()
    }


def _gate_query(expression, target_gate, instrumented_series):
    # A healthy scrape may no longer expose the application metric. Require a
    # recent sample of the actual instrumented series in addition to target health.
    metric_gate = f"min(timestamp({instrumented_series})) > time() - 90"
    return f"({expression}) and on() ({target_gate}) and on() ({metric_gate})"


def sample_value(payload: dict, evaluated_at: int, maximum: int) -> float | None:
    if payload["status"] != "success" or payload.get("warnings"):
        return None
    data = payload["data"]
    rows = data["result"]
    if data["resultType"] != "vector" or not isinstance(rows, list) or len(rows) != 1:
        return None
    row = rows[0]
    if row["metric"] != {}:
        return None
    timestamp, raw = row["value"]
    if (
        type(timestamp) not in (int, float)
        or not math.isfinite(timestamp)
        or abs(timestamp - evaluated_at) > 2
        or not isinstance(raw, str)
    ):
        return None
    value = float(raw)
    if not math.isfinite(value) or not 0 <= value <= maximum:
        return None
    return value


def query_metric(opener, port: int, expression: str, evaluated_at: int, maximum: int):
    # Only a local, explicitly configured port-forward is allowed. Neither the
    # Prometheus host nor the expression comes from a remote project payload.
    query = urlencode({"query": expression, "time": evaluated_at})
    endpoint = f"http://127.0.0.1:{port}/api/v1/query?{query}"
    try:
        with opener.open(endpoint, timeout=QUERY_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                return None
            body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            return None
        return sample_value(json.loads(body), evaluated_at, maximum)
    except (OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError):
        # Never expose query diagnostics or claim an unobserved value is zero.
        return None


def collect_http_metrics(port: str, namespace: str, opener) -> dict:
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid loopback Prometheus port")
    evaluated_at = int(time.time())
    observations = {
        name: query_metric(
            opener, int(port), expression, evaluated_at, METRIC_LIMITS[name]
        )
        for name, expression in queries(namespace).items()
    }
    rate = observations["requests_per_minute"]
    if not rate:
        observations["error_rate_percent"] = None
    if rate == 0:
        observations["p95_latency_ms"] = None
    return observations
