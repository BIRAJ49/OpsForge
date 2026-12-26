"""Test the operator-run external reporter without a cluster or HTTP requests."""

import importlib.util
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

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
        "container_restarts": 4,
        "cpu_cores": 0.35,
        "memory_mib": 178.0,
    }
    assert all(call.args[:2] == ("cluster", "checkout") for call in get.call_args_list)


@pytest.mark.parametrize(
    "metrics",
    [
        {"items": []},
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
    monkeypatch.setattr(reporter, "build_opener", Mock(return_value=opener))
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
    assert loads(request.data) == body
    assert opener.open.call_args.kwargs["timeout"] == 10
