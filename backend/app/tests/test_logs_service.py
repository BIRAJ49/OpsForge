from json import loads
from unittest.mock import Mock

import httpx
import pytest

from app.core.config import settings
from app.services import logs_service
from app.services.logs_service import _build_query

CRITICAL = '"(?i)(CRITICAL|FATAL)"'
ERROR = '"(?i)(ERROR|EXCEPTION|TRACEBACK)"'
WARNING = '"(?i)(WARN)"'


def test_logql_query_encodes_complete_string_literals():
    namespace = 'opsforge-"staging"'
    search = 'status="ready"\tlocation=C:\\logs\r\nprocessed café ☕'

    query = _build_query(namespace, search)
    selector, line_filter = query.split(" |= ", 1)

    assert loads(selector.removeprefix("{namespace=").removesuffix("}")) == namespace
    assert loads(line_filter) == search
    assert all(character not in query for character in "\r\n\t")


def test_logql_query_without_search_keeps_the_namespace_selector():
    assert _build_query("opsforge-staging", None) == '{namespace="opsforge-staging"}'
    assert _build_query(None, None) == '{namespace=~".+"}'


@pytest.mark.parametrize(
    ("severity", "lines"),
    [
        ("CRITICAL", f" |~ {CRITICAL}"),
        ("ERROR", f" !~ {CRITICAL} |~ {ERROR}"),
        ("WARNING", f" !~ {CRITICAL} !~ {ERROR} |~ {WARNING}"),
        ("INFO", f" !~ {CRITICAL} !~ {ERROR} !~ {WARNING}"),
    ],
)
def test_the_log_store_looks_for_the_severity(severity, lines):
    query = _build_query("shop", "disk", severity=severity)
    assert query == '{namespace="shop"} |= "disk"' + lines


def test_the_log_store_looks_for_the_service_by_its_first_label():
    query = _build_query("shop", None, 'say "hi"')
    selector, choices = query.split(" | ")
    assert selector == '{namespace="shop"}'
    assert choices.split(" or ") == [
        '(app="say \\"hi\\"")',
        '(app="" and app_kubernetes_io_name="say \\"hi\\"")',
        '(app="" and app_kubernetes_io_name="" and container="say \\"hi\\"")',
        '(app="" and app_kubernetes_io_name="" and container="" and pod="say \\"hi\\"")',
        '(app="" and app_kubernetes_io_name="" and container="" and pod="" and job="say \\"hi\\"")',
        '(app="" and app_kubernetes_io_name="" and container="" and pod="" and job="" and namespace="say \\"hi\\"")',
    ]


@pytest.fixture
def log_store(monkeypatch):
    """A log store that answers with one line of every kind, whatever it is asked."""
    lines = ["ERROR: disk is full", "a fatal error", "slow, warned twice", "GET / 200"]
    streams = [
        {
            "stream": {"namespace": "shop", label: name},
            "values": [[str(1_800_000_000_000_000_000 + n), line]],
        }
        for label, name in (("app", "api"), ("pod", "worker-1"), ("filename", "x"))
        for n, line in enumerate(lines)
    ]
    answer = {"status": "success", "data": {"result": streams}}
    request = httpx.Request("GET", "http://logs")
    ask = Mock(return_value=httpx.Response(200, json=answer, request=request))
    monkeypatch.setattr(settings, "LOGS_MODE", "loki")
    monkeypatch.setattr(httpx, "get", ask)
    return ask


@pytest.mark.parametrize(
    ("severity", "line"),
    [
        ("error", "ERROR: disk is full"),
        ("CRITICAL", "a fatal error"),
        ("Warning", "slow, warned twice"),
        ("INFO", "GET / 200"),
    ],
)
def test_logs_of_one_service_and_severity(log_store, severity, line):
    answer = logs_service.logs("worker-1", severity, "disk", "shop", 500)

    found = [
        (row["service"], row["severity"], row["message"]) for row in answer["rows"]
    ]
    assert found == [("worker-1", severity.upper(), line)]
    sent = log_store.call_args.kwargs["params"]
    assert sent["query"] == _build_query("shop", "disk", "worker-1", severity.upper())
    assert sent["limit"] == 500


def test_services_are_named_after_their_labels(log_store):
    assert logs_service.services("shop") == ["api", "shop", "worker-1"]


@pytest.mark.parametrize("limit", [-1, 0, 2001])
def test_the_number_of_lines_has_limits(client, admin_token, limit):
    headers = {"Authorization": f"Bearer {admin_token}"}
    response = client.get("/api/logs", headers=headers, params={"limit": limit})
    assert response.status_code == 422
