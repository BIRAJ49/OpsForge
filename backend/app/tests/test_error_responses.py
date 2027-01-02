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


def test_error_handlers_map_failures_without_details(caplog):
    import httpx
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import DBAPIError
    from app.core.exceptions import register_exception_handlers

    class DatabaseFailure(Exception):
        def __init__(self, state):
            super().__init__("private query parameters")
            self.sqlstate = state

    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/failure/{kind}")
    def fail(kind: str):
        if kind == "conflict":
            raise DBAPIError("private statement", {}, DatabaseFailure("23505"))
        if kind == "too-long":
            raise DBAPIError("private statement", {}, DatabaseFailure("22001"))
        if kind == "unavailable":
            raise DBAPIError("private statement", {}, DatabaseFailure("08006"))
        if kind == "database":
            raise DBAPIError("private statement", {}, DatabaseFailure("00000"))
        if kind == "timeout":
            raise httpx.ReadTimeout("private upstream")
        if kind == "upstream":
            raise httpx.ConnectError("private upstream")
        if kind == "verification":
            raise HTTPException(403, "Email verification required")
        if kind == "http":
            raise HTTPException(
                503,
                "private HTTP error",
                headers={"Retry-After": "10", "X-Private": "private header"},
            )
        raise RuntimeError("private exception")

    with TestClient(app, raise_server_exceptions=False) as client:
        for kind, status in [
            ("conflict", 409),
            ("too-long", 422),
            ("unavailable", 503),
            ("database", 500),
            ("timeout", 504),
            ("upstream", 502),
            ("verification", 403),
            ("http", 503),
            ("unexpected", 500),
        ]:
            response = client.get(f"/failure/{kind}")
            assert response.status_code == status
            assert "private" not in response.text
        assert (
            client.get("/failure/verification").json()["error_code"]
            == "EMAIL_VERIFICATION_REQUIRED"
        )
        response = client.get("/failure/http")
        assert response.headers["retry-after"] == "10"
        assert "x-private" not in response.headers
    for diagnostic in (
        "private query parameters",
        "private statement",
        "private upstream",
        "private HTTP error",
        "private exception",
    ):
        assert diagnostic not in caplog.text


def test_access_log_strips_query_and_preserves_path():
    from app.core.logging import SafeAccessLog

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        "%s %s %s %s %s",
        ("local", "GET", "/callback?code=private", "1.1", 200),
        None,
    )
    assert SafeAccessLog().filter(record)
    assert "/callback" in record.getMessage()
    assert "private" not in record.getMessage()
