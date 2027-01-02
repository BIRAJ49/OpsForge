"""The list of routes in the documentation is the list of routes of the server."""

import re
from pathlib import Path

from fastapi.routing import APIRoute

from app.core.permissions import get_current_user, require_admin
from app.main import app

REFERENCE = Path(__file__).parents[3] / "docs/api-reference.md"
ROW = re.compile(r"^\| ([A-Z]+) \| `([^`]+)` \| (\w+)", re.MULTILINE)
# Named in the introduction instead of a table.
IN_THE_TEXT = {"/api/health", "/api/health/live", "/api/health/ready", "/metrics"}
# OpsMind also answers under its first name.
EARLIER_NAME = "/api/chatbot/"
ACCESS = {require_admin: "Admin", get_current_user: "Authenticated"}


def _checks(dependant) -> set:
    return {dependant.call}.union(*(_checks(part) for part in dependant.dependencies))


def _access(route: APIRoute) -> str:
    checks = _checks(route.dependant)
    return next((name for check, name in ACCESS.items() if check in checks), "Open")


def test_the_reference_names_every_route_and_who_may_use_it():
    written = {
        (method, path): access if access in ACCESS.values() else "Open"
        for method, path, access in ROW.findall(REFERENCE.read_text())
    }
    served = {
        (method, route.path): _access(route)
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path not in IN_THE_TEXT
        and not route.path.startswith(EARLIER_NAME)
        for method in route.methods
    }
    assert written == served
