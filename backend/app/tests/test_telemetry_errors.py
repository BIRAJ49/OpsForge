from unittest.mock import Mock

from app.core.telemetry import public_telemetry
from app.services import logs_service, monitoring_service


def test_redaction_preserves_non_sensitive_lines():
    assert (
        public_telemetry("ready\nAuthorization: example\nhealthy")
        == "ready\n[REDACTED]\nhealthy"
    )
    assert public_telemetry("ordinary message") == "ordinary message"


def test_loki_redacts_and_falls_back(monkeypatch, caplog):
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
    assert logs_service.logs()["error"] == "LOGS_FALLBACK"
    assert logs_service.services()
    assert "internal diagnostic" not in caplog.text


def test_monitoring_alerts_and_fallback(monkeypatch, caplog):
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
    assert monitoring_service.alerts() == []
    assert monitoring_service.overview()["mode"] == "mock_fallback"
    assert monitoring_service.metric("cpu")["mode"] == "mock"
    assert "internal diagnostic" not in caplog.text
