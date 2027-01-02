"""Test the operator-run external reporter without a cluster or HTTP requests."""

import importlib.util
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from app import cluster_reporter

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/report-project-telemetry.py"
SPEC = importlib.util.spec_from_file_location("telemetry_reporter", SCRIPT)
assert SPEC and SPEC.loader
reporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reporter)


def pod(name, ready, restarts, **metadata):
    return {
        "metadata": {"name": name, "namespace": "checkout", **metadata},
        "spec": {"containers": [{"name": "app"}]},
        "status": {
            "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
            "containerStatuses": [{"restartCount": restarts}],
            "initContainerStatuses": [{"restartCount": 1}],
        },
    }


def metric(name, cpu, memory):
    return {
        "metadata": {"name": name, "namespace": "checkout"},
        "containers": [{"name": "app", "usage": {"cpu": cpu, "memory": memory}}],
    }


def test_collect_real_counts_and_quantities(monkeypatch):
    get = Mock(
        side_effect=[
            {
                "items": [
                    pod("api", True, 2),
                    pod("worker", False, 0),
                    pod("terminated", False, 1, deletionTimestamp="now"),
                ]
            },
            {
                "items": [
                    metric("api", "250m", "128Mi"),
                    metric("worker", "100000000n", "51200Ki"),
                ]
            },
        ]
    )
    monkeypatch.setattr(reporter, "kubectl", get)
    assert reporter.collect("cluster", "checkout") == {
        "pod_count": 2,
        "ready_pods": 1,
        "workload_count": 2,
        "ready_workloads": 1,
        "container_restarts": 4,
        "cpu_cores": 0.35,
        "memory_mib": 178.0,
    }
    assert all(call.args[:2] == ("cluster", "checkout") for call in get.call_args_list)


@pytest.mark.parametrize(
    "metrics",
    [
        {"items": []},
        {"items": [metric("other", "250m", "128Mi")]},
        {"items": [metric("api", "unrecognized", "128Mi")]},
        subprocess.TimeoutExpired("kubectl", 15),
    ],
)
def test_missing_usage_stays_unknown(monkeypatch, metrics):
    monkeypatch.setattr(
        reporter,
        "kubectl",
        Mock(
            side_effect=[
                {"items": [pod("api", True, 0)]},
                metrics,
            ]
        ),
    )
    report = reporter.collect("cluster", "checkout")
    assert report["ready_pods"] == 1
    assert report["cpu_cores"] is None
    assert report["memory_mib"] is None


def test_incomplete_container_usage_does_not_underreport():
    observed = pod("api", True, 0)
    observed["spec"]["containers"].append({"name": "sidecar"})
    assert reporter.usage([observed], [metric("api", "250m", "128Mi")], "checkout") == (
        None,
        None,
    )


def test_never_report_foreign_pods(monkeypatch):
    monkeypatch.setattr(
        reporter,
        "kubectl",
        Mock(
            return_value={
                "items": [pod("api", True, 0, namespace="foreign")],
            }
        ),
    )
    with pytest.raises(ValueError, match="namespace"):
        reporter.collect("cluster", "checkout")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/api",
        "https://user@example.com/api",
        "https://example.com/api?target=other",
        "https://example.com/other",
    ],
)
def test_reject_unsafe_destination(url):
    with pytest.raises(ValueError):
        reporter.endpoint(url, 1)


def test_https_endpoint_and_no_redirect():
    assert reporter.endpoint("https://example.com/api/", 1) == (
        "https://example.com/api/monitoring/external/1/snapshots"
    )
    assert reporter.NoRedirect().redirect_request(None, None, 302, "", {}, "") is None


def test_send_posts_only_numeric_snapshot_with_bearer(monkeypatch):
    from json import loads
    from unittest.mock import MagicMock

    opener = MagicMock()
    opener.open.return_value.__enter__.return_value.status = 200
    monkeypatch.setattr(cluster_reporter, "build_opener", Mock(return_value=opener))
    url = reporter.endpoint("https://example.com/api", 1)
    body = {
        "pod_count": 1,
        "ready_pods": 1,
        "container_restarts": 0,
        "cpu_cores": None,
        "memory_mib": None,
    }
    reporter.send(url, "example-token", body)
    request = opener.open.call_args.args[0]
    assert request.full_url == url
    assert request.method == "POST"
    assert request.get_header("Authorization") == "Bearer example-token"
    # Cloudflare answers the name that Python gives itself with 403.
    assert request.get_header("User-agent") == "opsforge-reporter"
    assert loads(request.data) == body
    assert opener.open.call_args.kwargs["timeout"] == 10


def test_log_tail_checks_scope_and_redacts_before_transmission(monkeypatch):
    monkeypatch.setattr(reporter, "kubectl", Mock(return_value=pod("api", True, 0)))
    output = Mock(
        return_value=(
            b"2026-12-26T01:00:00Z normal\n"
            b"2026-12-26T01:00:01Z Authorization: secret-value\n"
            b"-----BEGIN PRIVATE KEY-----\n"
            b"2026-12-26T01:00:02Z sensitive-body\n"
            b"2026-12-26T01:00:03Z -----END PRIVATE KEY-----\n"
            b"2026-12-26T01:00:04Z ready\n"
        )
    )
    monkeypatch.setattr(reporter, "kubectl_output", output)
    result = reporter.collect_logs("cluster", "checkout", "api", "app", True, 5)
    assert result["previous"] is True
    assert result["truncated"] is True
    assert [row["message"] for row in result["rows"]] == [
        "normal",
        "[REDACTED]",
        "[REDACTED]",
        "[REDACTED]",
        "ready",
    ]
    assert output.call_args.args[:2] == ("cluster", "checkout")
    assert "--previous=true" in output.call_args.args[2]
    assert "--tail=50" in output.call_args.args[2]
    assert "--since=5m" in output.call_args.args[2]
    assert reporter.endpoint("https://example.com/api", 7, "logs").endswith("/7/logs")


@pytest.mark.parametrize(
    "source", [pod("other", True, 0), pod("api", True, 0, namespace="foreign")]
)
def test_log_tail_rejects_foreign_sources(monkeypatch, source):
    monkeypatch.setattr(reporter, "kubectl", Mock(return_value=source))
    output = Mock()
    monkeypatch.setattr(reporter, "kubectl_output", output)
    with pytest.raises(ValueError, match="source"):
        reporter.collect_logs("cluster", "checkout", "api", "app")
    output.assert_not_called()


def test_log_tail_clips_long_rows_and_rejects_oversize_output(monkeypatch):
    monkeypatch.setattr(reporter, "kubectl", Mock(return_value=pod("api", True, 0)))
    output = Mock(return_value=b"2026-12-26T01:00:00Z " + b"x" * 1500)
    monkeypatch.setattr(reporter, "kubectl_output", output)
    report = reporter.collect_logs("cluster", "checkout", "api", "app")
    assert report["truncated"]
    assert len(report["rows"][0]["message"]) == 1000
    output.return_value = b"x" * (reporter.LOG_BYTES * 2 + 1)
    with pytest.raises(ValueError, match="limit"):
        reporter.collect_logs("cluster", "checkout", "api", "app")
