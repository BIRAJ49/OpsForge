import logging
import sys
import traceback

from app.core.logging import configure_logging


def test_validation_omits_rejected_password(client):
    response = client.post(
        "/api/auth/login", json={"email": "user@example.com", "password": "short"}
    )
    assert response.status_code == 422
    assert "short" not in response.text
    assert response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"


def test_framework_errors_preserve_protocol_headers(client):
    assert client.get("/api/projects").headers["www-authenticate"] == "Bearer"
    assert "POST" in client.get("/api/auth/login").headers["allow"]


def test_server_error_logs_omit_exception_values(caplog):
    configure_logging()
    logger = logging.getLogger("uvicorn.error")
    try:
        raise RuntimeError("private diagnostic value")
    except RuntimeError:
        logger.error("ASGI application failed", exc_info=sys.exc_info())
        logger.error(traceback.format_exc())
    assert "RuntimeError" in caplog.text
    assert "test_server_error_logs_omit_exception_values" in caplog.text
    assert "Application lifespan failed" in caplog.text
    assert "private diagnostic value" not in caplog.text
