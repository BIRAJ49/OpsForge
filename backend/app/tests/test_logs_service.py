from json import loads

from app.services.logs_service import _build_query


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
