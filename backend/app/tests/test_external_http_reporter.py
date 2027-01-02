"""Exercise the opt-in reporter and bounded Prometheus transport without live services."""

import importlib.util
import json
import sys
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from app.tests.test_project_telemetry_reporter import SCRIPT, metric, pod, reporter

MODULE = SCRIPT.parent / "project_http_metrics.py"
SPEC = importlib.util.spec_from_file_location("project_http_metrics", MODULE)
assert SPEC and SPEC.loader
http_metrics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(http_metrics)
STAMP = 1_800_000_000


def vector(value, stamp=STAMP, labels=None):
    return {
        "status": "success",
        "data": {
            "resultType": "vector",
            "result": [{"metric": labels or {}, "value": [stamp, value]}],
        },
    }


def reply(payload=None, *, raw=None, status=200):
    response = MagicMock()
    response.__enter__.return_value.status = status
    response.__enter__.return_value.read.return_value = (
        raw if raw is not None else json.dumps(payload).encode()
    )
    return response


def test_queries_are_scope_limited_and_scrape_health_gated():
    queries = http_metrics.queries("checkout")
    assert set(queries) == set(http_metrics.METRIC_LIMITS)
    selector = 'namespace="checkout",opsforge_scope="project-http"'
    for query in queries.values():
        assert selector in query
        assert f"min(up{{{selector}}}) == 1" in query
        assert query.count("> time() - 90") == 2
        assert "[5m]" in query
    assert 'status_code=~"[1-5][0-9][0-9]"' in queries["requests_per_minute"]
    assert 'status_code=~"5[0-9][0-9]"' in queries["error_rate_percent"]
    assert "or 0 *" in queries["error_rate_percent"]
    assert "> 0)" in queries["error_rate_percent"]
    assert "histogram_quantile(0.95" in queries["p95_latency_ms"]
    assert "1000 *" in queries["p95_latency_ms"]


def test_collector_combines_real_aggregates_with_workload_snapshot(monkeypatch):
    monkeypatch.setenv("OPSFORGE_HTTP_PROMETHEUS_PORT", "19090")
    monkeypatch.syspath_prepend(str(MODULE.parent))
    monkeypatch.setitem(sys.modules, "project_http_metrics", http_metrics)
    monkeypatch.setattr(http_metrics.time, "time", lambda: STAMP)
    monkeypatch.setattr(
        reporter,
        "kubectl",
        Mock(
            side_effect=[
                {"items": [pod("api", True, 0)]},
                {"items": [metric("api", "250m", "128Mi")]},
            ]
        ),
    )
    opener = Mock()
    replies = [reply(vector("120.5")), reply(vector("2.5")), reply(vector("82.1"))]
    opener.open.side_effect = replies
    build = Mock(return_value=opener)
    monkeypatch.setattr(reporter, "build_opener", build)
    report = reporter.collect("cluster", "checkout")
    assert report == {
        "pod_count": 1,
        "ready_pods": 1,
        "workload_count": 1,
        "ready_workloads": 1,
        "container_restarts": 1,
        "cpu_cores": 0.25,
        "memory_mib": 128.0,
        "requests_per_minute": 120.5,
        "error_rate_percent": 2.5,
        "p95_latency_ms": 82.1,
    }
    proxy, redirects = build.call_args.args
    assert proxy.proxies == {}
    assert isinstance(redirects, reporter.NoRedirect)
    for call, response, expression in zip(
        opener.open.call_args_list,
        replies,
        http_metrics.queries("checkout").values(),
        strict=True,
    ):
        url = urlsplit(call.args[0])
        assert url.hostname == "127.0.0.1" and url.port == 19090
        assert url.path == "/api/v1/query"
        assert parse_qs(url.query) == {"query": [expression], "time": [str(STAMP)]}
        assert call.kwargs["timeout"] == 5
        response.__enter__.return_value.read.assert_called_once_with(16 * 1024 + 1)


@pytest.mark.parametrize(
    "value",
    [
        "NaN",
        "+Inf",
        "-Inf",
        "-1",
        "101",
        "not-a-number",
        0,
    ],
)
def test_invalid_aggregate_values_are_unknown(value):
    opener = Mock()
    opener.open.return_value = reply(vector(value))
    assert http_metrics.query_metric(opener, 9090, "expression", STAMP, 100) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "error"},
        {"status": "success", "data": {"resultType": "vector", "result": []}},
        {"status": "success", "data": {"resultType": "matrix", "result": []}},
        vector("1", stamp=STAMP - 30),
        vector("1", stamp=True),
        vector("1", labels={"namespace": "foreign"}),
        {**vector("1"), "warnings": ["incomplete response"]},
        None,
    ],
)
def test_missing_partial_unscoped_or_old_results_are_unknown(payload):
    opener = Mock()
    opener.open.return_value = reply(payload)
    assert http_metrics.query_metric(opener, 9090, "expression", STAMP, 100) is None


@pytest.mark.parametrize(
    "port", ["", "0", "65536", "http://127.0.0.1", "9090/other", "１２３", "-1"]
)
def test_invalid_port_never_connects(port):
    opener = Mock()
    with pytest.raises(ValueError, match="Invalid loopback"):
        http_metrics.collect_http_metrics(port, "checkout", opener)
    opener.open.assert_not_called()


def test_idle_traffic_and_failed_scrapes_stay_distinct(monkeypatch):
    monkeypatch.setattr(http_metrics.time, "time", lambda: STAMP)
    opener = Mock()
    opener.open.side_effect = [
        reply(vector("0")),
        reply(vector("0")),
        reply(vector("18")),
    ]
    idle = http_metrics.collect_http_metrics("9090", "checkout", opener)
    assert idle == {
        "requests_per_minute": 0,
        "error_rate_percent": None,
        "p95_latency_ms": None,
    }
    opener.open.side_effect = [
        OSError("upstream diagnostic"),
        reply(raw=b"x" * (http_metrics.MAX_RESPONSE_BYTES + 1)),
        reply(vector("30"), status=503),
    ]
    assert http_metrics.collect_http_metrics(
        "9090", "checkout", opener
    ) == dict.fromkeys(idle)
    opener.open.side_effect = [
        reply(raw=b"not-json"),
        reply(vector("5")),
        reply(vector("18")),
    ]
    assert http_metrics.collect_http_metrics("9090", "checkout", opener) == {
        "requests_per_minute": None,
        "error_rate_percent": None,
        "p95_latency_ms": 18,
    }
