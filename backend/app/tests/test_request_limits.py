"""Every text has a longest length, and a value that cannot be saved is refused."""

import io
import zipfile

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func, inspect, select

from app.api.routes import guest
from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.main import app
from app.models.audit_log import AuditLog
from app.models.guest_usage import GuestUsage
from app.models.incident import Incident
from app.models.project_analysis import UploadedProject
from app.models.user import User, UserRole
from app.schemas.chatbot import MessageAttachment
from app.schemas.external_project_logs import ExternalLogLine
from app.schemas.request_input import RequestInput
from app.services import incident_service, project_service
from app.services.external_alert_incident_service import EXTERNAL_INCIDENT_SOURCE
from app.services.incident_service import every_incident
from app.services.project_service import every_project
from app.tests.test_chatbot_foundation import make_project, token_for

PROJECTS = "/api/projects"
INCIDENTS = "/api/incidents"
UPLOAD = "/api/projects/upload"
LOGIN = "/api/auth/login"
EMAIL = "owner@example.com"
PROJECT = {
    "name": "shop",
    "app_type": "backend",
    "deployment_type": "kubernetes",
    "environment": "dev",
}
INCIDENT = {"title": "Shop is down", "severity": "high", "affected_service": "shop"}
LIMITS = {"maxLength", "pattern", "enum", "const"}
# Their length is fixed by what they are.
SHORT_FORMATS = {"email", "uuid", "date-time"}


@pytest.fixture
def owner(client):
    """Signed in without a password, which takes long to check."""
    with SessionLocal() as db:
        user = User(
            name="Owner",
            email=EMAIL,
            password_hash="unused",
            role=UserRole.USER,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture
def project_id(client, owner):
    return make_project(client, owner)


@pytest.fixture
def incident_id(client, owner, project_id):
    answer = client.post(
        INCIDENTS, headers=owner, json={**INCIDENT, "project_id": project_id}
    )
    return answer.json()["data"]["id"]


def _unlimited(node, schemas, where):
    """The places in a description of a request where a text can have any length."""
    if "$ref" in node:
        node = schemas[node["$ref"].rpartition("/")[2]]
    for part in node.get("anyOf", []):
        yield from _unlimited(part, schemas, where)
    for name, part in node.get("properties", {}).items():
        yield from _unlimited(part, schemas, f"{where}.{name}")
    if node.get("type") == "array":
        if "maxItems" not in node:
            yield where
        yield from _unlimited(node["items"], schemas, f"{where}[]")
    is_text = node.get("type") == "string" and "contentMediaType" not in node
    if is_text and node.get("format") not in SHORT_FORMATS and not LIMITS & node.keys():
        yield where


def _inputs(operation):
    for parameter in operation.get("parameters", []):
        yield parameter["name"], parameter["schema"]
    for content in operation.get("requestBody", {}).get("content", {}).values():
        yield "body", content["schema"]


def test_every_text_of_a_request_has_a_longest_length():
    description = app.openapi()
    schemas = description["components"]["schemas"]
    found = [
        f"{method} {path}: {place}"
        for path, methods in description["paths"].items()
        for method, operation in methods.items()
        for name, schema in _inputs(operation)
        for place in _unlimited(schema, schemas, name)
    ]
    assert found == []


def _models(kind):
    """A model and those inside it."""
    if isinstance(kind, type) and issubclass(kind, BaseModel):
        yield kind
        for field in kind.model_fields.values():
            yield from _models(field.annotation)
    for part in getattr(kind, "__args__", ()):
        yield from _models(part)


def _takes_any_character(model):
    return any(
        field.annotation in (str, str | None, dict, dict | None)
        and not any(getattr(rule, "pattern", None) for rule in field.metadata)
        for field in model.model_fields.values()
    )


def test_every_model_of_a_request_refuses_nul():
    # Logs and attached files can contain it. They are cleaned instead.
    cleaned = {MessageAttachment, ExternalLogLine}
    models = {
        model
        for route in app.routes
        if isinstance(route, APIRoute) and route.body_field
        for model in _models(route.body_field.field_info.annotation)
    }
    careless = {
        model
        for model in models - cleaned
        if _takes_any_character(model) and not issubclass(model, RequestInput)
    }
    assert careless == set()


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
def test_nul_in_a_password_is_refused_for_everybody(client, email):
    token_for(client, EMAIL)
    answer = client.post(LOGIN, json={"email": email, "password": "password\0-123"})
    assert answer.status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"name": "sh\0op"},
        {"description": "x" * 8_001},
        {"description": "a\0b"},
        {"stack": "x" * 256},
    ],
)
def test_a_project_has_to_fit(client, owner, change):
    answer = client.post(PROJECTS, headers=owner, json={**PROJECT, **change})
    assert answer.status_code == 422


def test_nul_is_also_found_inside_a_list_or_an_object(client, owner, project_id):
    analysis = f"{PROJECTS}/{project_id}"
    profile = client.put(
        f"{analysis}/analysis/profile",
        headers=owner,
        json={"project_profile": {"apps": [{"name\0": "shop"}]}},
    )
    assert profile.status_code == 422
    files = client.post(
        f"{analysis}/generate", headers=owner, json={"selected_file_paths": ["a\0"]}
    )
    assert files.status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"title": "x" * 256},
        {"affected_service": "x" * 161},
        {"evidence": "x" * 20_001},
        {"root_cause_summary": "x" * 2_001},
        {"title": None},
        {"severity": None},
        {"affected_service": None},
        {"status": None},
    ],
)
def test_a_change_of_an_incident_has_to_fit(client, owner, incident_id, change):
    answer = client.patch(f"{INCIDENTS}/{incident_id}", headers=owner, json=change)
    assert answer.status_code == 422


@pytest.mark.parametrize(
    "name", ["name", "stack", "app_type", "deployment_type", "environment"]
)
def test_a_needed_value_of_a_project_cannot_be_emptied(client, owner, project_id, name):
    path = f"{PROJECTS}/{project_id}"
    assert client.patch(path, headers=owner, json={name: None}).status_code == 422


def test_the_description_of_a_project_can_be_emptied(client, owner, project_id):
    path = f"{PROJECTS}/{project_id}"
    client.patch(path, headers=owner, json={"description": "Sells shoes"})
    answer = client.patch(path, headers=owner, json={"description": None})
    assert answer.json()["data"]["description"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"project_name": "a"},
        {"project_name": "sh\0op"},
        {"description": "x" * 8_001},
        {"branch_name": "x" * 256},
    ],
)
def test_the_form_of_an_upload_has_to_fit(client, owner, change):
    answer = client.post(
        UPLOAD,
        headers=owner,
        data={"project_name": "shop", **change},
        files={"file": ("shop.zip", b"", "application/zip")},
    )
    assert answer.status_code == 422


def _archive():
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("requirements.txt", "flask\n")
    return packed.getvalue()


def test_long_names_of_an_upload_are_saved(client, owner):
    branch = "feature/" + "x" * 240
    answer = client.post(
        UPLOAD,
        headers=owner,
        data={"project_name": "shop", "branch_name": branch},
        files={"file": ("x" * 600 + ".zip", _archive())},
    )
    assert answer.status_code == 201
    with SessionLocal() as db:
        upload = db.scalar(select(UploadedProject))
        assert upload.branch_name == branch
        assert len(upload.original_filename) == 500


def test_the_name_of_a_browser_is_cut(client):
    token_for(client, EMAIL)
    answer = client.post(
        LOGIN,
        headers={"User-Agent": "x" * 600},
        json={"email": EMAIL, "password": "password-123"},
    )
    assert answer.status_code == 200
    with SessionLocal() as db:
        newest = select(AuditLog.user_agent).order_by(AuditLog.id.desc())
        assert db.scalar(newest) == "x" * 500


def test_a_long_address_can_ask_for_a_code(client):
    email = f"{'a' * 60}@{'b' * 60}.{'c' * 60}.example.com"
    token_for(client, email)
    answer = client.post("/api/auth/forgot-password", json={"email": email})
    assert answer.status_code == 200


def test_only_uploads_can_be_large(client, owner):
    answer = client.post(
        PROJECTS, headers=owner, json={**PROJECT, "description": "x" * 2_000_000}
    )
    assert answer.status_code == 413


@pytest.mark.parametrize("path", [PROJECTS, INCIDENTS])
def test_nobody_creates_more_than_thirty_a_minute(client, owner, path):
    answers = [client.post(path, headers=owner, json={}) for _ in range(31)]
    assert [answer.status_code for answer in answers] == [422] * 30 + [429]


def test_an_account_has_room_for_some_projects(client, owner, project_id, monkeypatch):
    monkeypatch.setattr(project_service, "MOST_PROJECTS", 1)
    refused = client.post(PROJECTS, headers=owner, json=PROJECT)
    assert refused.status_code == 409
    assert refused.json()["error_code"] == "PROJECT_LIMIT"
    other = token_for(client, "other@example.com")
    assert client.post(PROJECTS, headers=other, json=PROJECT).status_code == 201


def test_a_full_account_is_told_so_after_an_upload(
    client, owner, project_id, monkeypatch
):
    monkeypatch.setattr(project_service, "MOST_PROJECTS", 1)
    answer = client.post(
        UPLOAD,
        headers=owner,
        data={"project_name": "shop"},
        files={"file": ("shop.zip", _archive())},
    )
    assert answer.json()["error_code"] == "PROJECT_LIMIT"


def test_an_account_has_room_for_some_incidents(
    client, owner, project_id, incident_id, monkeypatch
):
    monkeypatch.setattr(incident_service, "MOST_INCIDENTS", 2)
    with SessionLocal() as db:
        alert = {**INCIDENT, "source": EXTERNAL_INCIDENT_SOURCE}
        db.add(Incident(project_id=project_id, **alert))
        db.commit()
    request = {**INCIDENT, "project_id": project_id}
    answers = [client.post(INCIDENTS, headers=owner, json=request) for _ in range(2)]
    assert [answer.status_code for answer in answers] == [201, 409]
    assert answers[1].json()["error_code"] == "INCIDENT_LIMIT"


def test_lists_leave_out_the_long_texts(client, admin_token, incident_id):
    admin = {"Authorization": f"Bearer {admin_token}"}
    (listed,) = client.get("/api/admin/projects", headers=admin).json()["data"]
    assert "description" not in listed
    assert client.get("/api/admin/incidents", headers=admin).status_code == 200
    with SessionLocal() as db:
        assert "description" in inspect(db.scalar(every_project())).unloaded
        assert "evidence" in inspect(db.scalar(every_incident())).unloaded


def test_an_incident_knows_who_resolved_it(client, owner, incident_id):
    path = f"{INCIDENTS}/{incident_id}"
    resolved = client.patch(path, headers=owner, json={"status": "resolved"})
    first = resolved.json()["data"]
    assert first["resolved_by"] is not None
    again = client.patch(path, headers=owner, json={"title": "Shop was down"})
    assert again.json()["data"]["resolved_at"] == first["resolved_at"]
    opened = client.patch(path, headers=owner, json={"status": "open"}).json()["data"]
    assert (opened["resolved_at"], opened["resolved_by"]) == (None, None)


def _count(client, name):
    return client.post("/api/guest/usage/increment", headers={"X-Guest-Id": name})


def test_one_address_cannot_be_many_visitors(client, monkeypatch):
    monkeypatch.setattr(guest, "BROWSERS_OF_ONE_ADDRESS", 2)
    answers = [_count(client, name) for name in ("a", "b", "c", "a")]
    assert [answer.status_code for answer in answers] == [200, 200, 429, 200]
    with SessionLocal() as db:
        assert db.scalar(select(func.count(GuestUsage.id))) == 2


def test_visitors_cannot_count_without_end(client):
    answers = [_count(client, f"browser-{number}") for number in range(31)]
    assert answers[-1].status_code == 429
    assert answers[-2].status_code == 200


def test_the_name_of_a_visitor_has_to_fit():
    assert _count(TestClient(app), "x" * 101).status_code == 422
