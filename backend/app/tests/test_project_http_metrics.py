from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.services import monitoring_service as service
from app.services.namespace_service import new_project_namespace


@pytest.fixture
def project():
    return SimpleNamespace(
        id=42, namespace=new_project_namespace("dev"), environment="dev"
    )


@pytest.fixture
def instrumented(monkeypatch, project):
    monkeypatch.setattr(service.settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(service.settings, "PROJECT_HTTP_METRICS_ENABLED", True)
    proof = Mock(return_value=project.namespace)
    monkeypatch.setattr(service, "verify_project_namespace", proof)
    return proof


def test_http_metric_queries_use_only_verified_namespace_and_trusted_label(project):
    queries = service._project_http_queries(project.namespace)
    assert set(queries) == {
        "requests_per_minute",
        "error_rate_percent",
        "p95_latency_ms",
    }
    for query in queries.values():
        assert f'namespace="{project.namespace}"' in query
        assert 'opsforge_scope="project-http"' in query
        assert "apiserver_request" not in query
    assert queries["requests_per_minute"].startswith("60 * sum(rate(")
    error_query = queries["error_rate_percent"]
    assert 'status_code=~"5.."' in error_query
    assert 'status_code=~"[1-5][0-9][0-9]"' in error_query
    assert "or 0 * " in error_query and " > 0)" in error_query
    assert "histogram_quantile(0.95" in queries["p95_latency_ms"]
    assert "1000 *" in queries["p95_latency_ms"]


def test_http_series_distinguish_measured_zero_from_missing_and_failed(
    monkeypatch, project, instrumented
):
    queries = service._project_http_queries(project.namespace)

    def prometheus(path, params):
        if path == "/api/v1/alerts":
            return {"alerts": []}
        query = params["query"]
        assert f'namespace="{project.namespace}"' in query
        if query == queries["p95_latency_ms"]:
            raise RuntimeError("private upstream error")
        if query == queries["error_rate_percent"]:
            return {"result": [{"values": [[1700000000, "NaN"]]}]}
        return {"result": [{"values": [[1700000000, "0"]]}]}

    get = Mock(side_effect=prometheus)
    monkeypatch.setattr(service, "_prometheus_get", get)
    result = service.project_telemetry(project)
    assert result["http_metrics_mode"] == "prometheus"
    assert result["http_metrics"]["requests_per_minute"]["data"][0]["value"] == 0
    assert result["http_metrics"]["error_rate_percent"] == {"mode": "empty", "data": []}
    assert result["http_metrics"]["p95_latency_ms"] == {
        "mode": "unavailable",
        "data": [],
    }
    assert result["metrics_mode"] == "prometheus"
    assert get.call_count == 7
    instrumented.assert_called_once_with(project)


@pytest.mark.parametrize(
    "raw,mode", [(None, "empty"), ("NaN", "empty"), ("0.5", "prometheus")]
)
def test_http_aggregate_modes(monkeypatch, project, instrumented, raw, mode):
    def query(path, params):
        if path == "/api/v1/alerts":
            return {"alerts": []}
        return {"result": [] if raw is None else [{"values": [[1700000000, raw]]}]}

    monkeypatch.setattr(service, "_prometheus_get", query)
    result = service.project_telemetry(project)
    assert result["http_metrics_mode"] == mode
    assert len(result["http_metrics"]) == 3


def test_http_metrics_disabled_never_query_application_metrics(
    monkeypatch, project, instrumented
):
    monkeypatch.setattr(service.settings, "PROJECT_HTTP_METRICS_ENABLED", False)
    get = Mock(return_value={"result": [], "alerts": []})
    monkeypatch.setattr(service, "_prometheus_get", get)
    result = service.project_telemetry(project)
    assert result["http_metrics_mode"] == "disabled"
    assert result["http_metrics"] == {}
    assert get.call_count == 4
    assert not any(
        "opsforge_scope" in call.args[1].get("query", "") for call in get.call_args_list
    )


def test_unverified_namespace_skips_all_metrics(monkeypatch, project, instrumented):
    get = Mock()
    monkeypatch.setattr(service, "_prometheus_get", get)
    instrumented.side_effect = HTTPException(409, "namespace unverified")
    result = service.project_telemetry(project)
    assert result["http_metrics_mode"] == "unavailable"
    assert result["http_metrics"] == {}
    get.assert_not_called()
