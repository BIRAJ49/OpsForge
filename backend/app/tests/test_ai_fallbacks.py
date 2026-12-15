import json
from unittest.mock import Mock

import httpx
import pytest
from app.services import ai_service as ai


SPEC = {
    "file_name": "Dockerfile",
    "file_path": "Dockerfile",
    "file_type": "docker",
    "content": "FROM scratch",
}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(ai.settings, "AI_ENABLED", True)
    monkeypatch.setattr(ai.settings, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(ai.settings, "OPENROUTER_API_KEY", "example")
    monkeypatch.setattr(ai, "_openrouter_model_candidates", lambda: ["first", "second"])


def response(value):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(value)}}]},
        request=httpx.Request("POST", "https://example.invalid"),
    )


@pytest.mark.parametrize(
    "operation,args,payload",
    [
        (
            ai.suggest_kubernetes_fix,
            ({}, {}),
            {"likely_cause": "Example cause", "suggested_fix": "Example fix"},
        ),
        (
            ai.suggest_detailed_kubernetes_fix,
            ({}, {}),
            {"likely_cause": "Example cause", "suggested_fix": "Example fix"},
        ),
        (ai.suggest_project_profile, ({}, {}), {"frontend": {"enabled": True}}),
        (
            ai.suggest_generated_file_content,
            (SPEC, {}, {}),
            {"content": "FROM scratch"},
        ),
    ],
)
def test_model_fallback_and_success(monkeypatch, configured, operation, args, payload):
    monkeypatch.setattr(
        ai.httpx, "post", Mock(side_effect=[httpx.Response(429), response(payload)])
    )
    diagnostics = {}
    assert operation(*args, diagnostics) is not None
    assert diagnostics["attempted"] is True
    assert diagnostics["selected_model"] == "second"
    assert diagnostics["last_error"] is None


def test_unavailable_provider_and_redacted_failures(monkeypatch, configured, caplog):
    diagnostics = {}
    monkeypatch.setattr(ai.settings, "AI_ENABLED", False)
    assert ai.suggest_kubernetes_fix({}, {}, diagnostics) is None
    assert diagnostics["attempted"] is False
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    monkeypatch.setattr(ai.settings, "AI_ENABLED", True)
    monkeypatch.setattr(
        ai.httpx,
        "post",
        Mock(
            side_effect=[
                httpx.ReadTimeout("internal diagnostic"),
                RuntimeError("internal diagnostic"),
            ]
        ),
    )
    assert ai.suggest_project_profile({}, {}, diagnostics) is None
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    assert "internal diagnostic" not in caplog.text


def test_invalid_output_and_text_fallback(monkeypatch, configured):
    monkeypatch.setattr(ai.httpx, "post", Mock(return_value=response({})))
    diagnostics = {}
    assert ai.suggest_generated_file_content(SPEC, {}, {}, diagnostics) is None
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    text = httpx.Response(
        200,
        json={"choices": [{"message": {"content": "Inspect the pod status."}}]},
        request=httpx.Request("POST", "https://example.invalid"),
    )
    monkeypatch.setattr(ai.httpx, "post", Mock(return_value=text))
    assert (
        ai.suggest_kubernetes_fix({}, {}, {})["suggested_fix"]
        == "Inspect the pod status."
    )
    assert ai.suggest_detailed_kubernetes_fix({}, {}, {}) is None
