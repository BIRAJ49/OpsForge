from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.core.telemetry import public_telemetry
from app.services import logs_service, monitoring_service


def test_redaction_preserves_non_sensitive_lines():
    assert (
        public_telemetry("ready\nAuthorization: example\nhealthy")
        == "ready\n[REDACTED]\nhealthy"
    )
    assert public_telemetry("ordinary message") == "ordinary message"


def test_loki_redacts_and_reports_outages(monkeypatch, caplog):
    monkeypatch.setattr(logs_service.settings, "LOGS_MODE", "loki")
    response = Mock()
    response.json.return_value = {
        "status": "success",
        "data": {
            "result": [
                {
                    "stream": {"app": "example", "namespace": "dev"},
                    "values": [
                        ["1000000000", "healthy"],
                        ["2000000000", "Authorization: example"],
                    ],
                }
            ]
        },
    }
    get = Mock(return_value=response)
    monkeypatch.setattr(logs_service.httpx, "get", get)
    result = logs_service.logs(namespace="dev")
    assert result["mode"] == "loki"
    assert [row["message"] for row in result["rows"]] == ["[REDACTED]", "healthy"]
    assert logs_service.services("dev") == ["example"]
    get.side_effect = RuntimeError("internal diagnostic")
    assert logs_service.logs()["error"] == "LOGS_UNAVAILABLE"
    assert logs_service.services() == []
    assert "internal diagnostic" not in caplog.text


def test_monitoring_alerts_and_unavailable_source(monkeypatch, caplog):
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    get = Mock(
        return_value={
            "alerts": [
                {
                    "state": "firing",
                    "labels": {"alertname": "Example"},
                    "annotations": {"summary": "Authorization: example"},
                }
            ]
        }
    )
    monkeypatch.setattr(monitoring_service, "_prometheus_get", get)
    assert monitoring_service.alerts()[0]["summary"] == "[REDACTED]"
    get.side_effect = RuntimeError("internal diagnostic")
    with pytest.raises(HTTPException) as exc:
        monitoring_service.alerts()
    assert exc.value.status_code == 503
    overview = monitoring_service.overview()
    assert overview["mode"] == "unavailable"
    assert overview["active_alerts"] is None
    assert all(overview[field] is None for field in monitoring_service.SUMMARY_METRICS)
    assert monitoring_service.metric("cpu") == {
        "metric": "cpu",
        "mode": "unavailable",
        "data": [],
    }
    assert "internal diagnostic" not in caplog.text


@pytest.mark.parametrize(
    ("environment", "configured", "expected"),
    [
        ("development", "mock", "mock"),
        ("test", "mock", "mock"),
        ("production", "mock", "disabled"),
        ("production", "unknown", "disabled"),
    ],
)
def test_monitoring_sample_mode_is_local_only(
    monkeypatch, environment, configured, expected
):
    monkeypatch.setattr(monitoring_service.settings, "APP_ENV", environment)
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", configured)
    get = Mock()
    monkeypatch.setattr(monitoring_service, "_prometheus_get", get)

    overview = monitoring_service.overview()
    metric = monitoring_service.metric("cpu")
    assert overview["mode"] == metric["mode"] == expected
    if expected == "mock":
        assert overview["cpu_usage"] == 63
        assert metric["data"]
        assert monitoring_service.alerts() == []
    else:
        assert overview["cpu_usage"] is None
        assert overview["active_alerts"] is None
        assert metric["data"] == []
        with pytest.raises(HTTPException) as exc:
            monitoring_service.alerts()
        assert exc.value.status_code == 503
    get.assert_not_called()


def test_monitoring_summary_distinguishes_missing_observations_from_zero(monkeypatch):
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    queries = monitoring_service.PROMETHEUS_QUERIES

    def lookup(path, params):
        if path == "/api/v1/alerts":
            return {"alerts": []}
        query = params["query"]
        values = {
            queries["cpu"]: [{"value": [0, "0"]}],
            queries["latency"]: [{"value": [0, "123.456"]}],
            queries["error-rate"]: [{"value": [0, "NaN"]}],
        }
        return {"result": values.get(query, [])}

    monkeypatch.setattr(monitoring_service, "_prometheus_get", lookup)
    result = monitoring_service.overview()
    assert result["mode"] == "prometheus"
    assert result["cpu_usage"] == 0
    assert result["api_latency_ms"] == 123.46
    assert result["memory_usage"] is None
    assert result["error_rate"] is None
    assert result["active_alerts"] == 0

    def missing_alerts(path, params):
        if path == "/api/v1/alerts":
            raise RuntimeError("unreachable")
        return lookup(path, params)

    monkeypatch.setattr(monitoring_service, "_prometheus_get", missing_alerts)
    result = monitoring_service.overview()
    assert result["mode"] == "prometheus"
    assert result["cpu_usage"] == 0
    assert result["active_alerts"] is None


def test_monitoring_empty_and_ambiguous_instant_queries(monkeypatch):
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    get = Mock(return_value={"result": [], "alerts": []})
    monkeypatch.setattr(monitoring_service, "_prometheus_get", get)
    result = monitoring_service.overview()
    assert result["mode"] == "empty"
    assert result["active_alerts"] == 0
    assert all(result[field] is None for field in monitoring_service.SUMMARY_METRICS)
    get.return_value = {"result": [{"value": [0, "1"]}, {"value": [0, "2"]}]}
    assert monitoring_service.overview()["mode"] == "unavailable"


def test_monitoring_range_uses_real_finite_points_and_explicit_states(monkeypatch):
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    get = Mock(
        return_value={
            "result": [{"values": [[1000, "0"], [1001, "NaN"], [1002, "1.25"]]}]
        }
    )
    monkeypatch.setattr(monitoring_service, "_prometheus_get", get)
    result = monitoring_service.metric("cpu")
    assert result["mode"] == "prometheus"
    assert [point["value"] for point in result["data"]] == [0, 1.25]
    assert get.call_args.args[1]["step"] == "5m"

    get.return_value = {"result": [{"values": [[1000, "+Inf"]]}]}
    assert monitoring_service.metric("cpu") == {
        "metric": "cpu",
        "mode": "empty",
        "data": [],
    }
    get.return_value = {"result": [{}, {}]}
    assert monitoring_service.metric("cpu")["mode"] == "unavailable"
    assert monitoring_service.metric("unknown")["mode"] == "disabled"


def test_monitoring_alert_endpoint_reports_outage(client, admin_token, monkeypatch):
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(
        monitoring_service, "_prometheus_get", Mock(side_effect=RuntimeError("offline"))
    )
    response = client.get(
        "/api/monitoring/alerts",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 503
    assert response.json() == {
        "success": False,
        "message": "Service temporarily unavailable",
        "error_code": "SERVICE_UNAVAILABLE",
    }
    assert "offline" not in response.text
