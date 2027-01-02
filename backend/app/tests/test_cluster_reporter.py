"""The reporter that a user installs in their own cluster."""

import io
import json
import ssl
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, Mock
from urllib.error import HTTPError, URLError

import pytest
import yaml

from app import cluster_reporter as reporter
from app.services.reporter_manifest_service import IMAGE, reporter_manifest
from app.tests.test_project_telemetry_reporter import metric, pod

ADDRESS = "https://opsforge.example/api/monitoring/external/7/snapshots"


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The files that Kubernetes mounts into the pod."""
    account, settings = tmp_path / "account", tmp_path / "settings"
    account.mkdir()
    settings.mkdir()
    (account / "namespace").write_text("checkout")
    (account / "token").write_text("cluster\n")
    (settings / "token").write_text("first\n")
    (settings / "url").write_text(ADDRESS)
    monkeypatch.setattr(reporter, "ACCOUNT", account)
    monkeypatch.setattr(reporter, "SETTINGS", settings)
    return settings


def _refusal(code):
    return HTTPError(ADDRESS, code, "refused", {}, io.BytesIO())


def _objects(client, namespace="my-shop"):
    response = client.get(f"/api/monitoring/reporter/{namespace}.yaml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    return {item["kind"]: item for item in yaml.safe_load_all(response.text)}


def test_everybody_can_read_what_the_command_installs(client):
    objects = _objects(client)
    assert set(objects) == {
        "ServiceAccount",
        "Role",
        "RoleBinding",
        "ConfigMap",
        "Deployment",
    }
    assert {item["metadata"]["namespace"] for item in objects.values()} == {"my-shop"}
    assert {item["metadata"]["name"] for item in objects.values()} == {reporter.NAME}
    assert objects["Role"]["rules"] == [
        {"apiGroups": ["", "metrics.k8s.io"], "resources": ["pods"], "verbs": ["list"]}
    ]
    assert objects["RoleBinding"]["subjects"] == [
        {"kind": "ServiceAccount", "name": reporter.NAME, "namespace": "my-shop"}
    ]


def test_the_program_runs_without_rights_on_its_node(client):
    template = _objects(client)["Deployment"]["spec"]["template"]
    [container] = template["spec"]["containers"]
    assert container["image"] == IMAGE
    assert template["spec"]["securityContext"]["runAsNonRoot"] is True
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    assert container["resources"]["limits"] == {"cpu": "200m", "memory": "128Mi"}


def test_the_program_arrives_readable_and_needs_only_python(client, tmp_path):
    program = _objects(client)["ConfigMap"]["data"]["reporter.py"]
    assert "  reporter.py: |\n" in reporter_manifest("my-shop")
    copy = tmp_path / "reporter.py"
    copy.write_text(program)
    imported = "import runpy, sys; runpy.run_path(sys.argv[1])"
    command = [sys.executable, "-I", "-S", "-c", imported, str(copy)]
    subprocess.run(command, check=True, timeout=30)


@pytest.mark.parametrize("namespace", ["My-Shop", "-shop", "shop-", "a" * 64, "a b"])
def test_only_names_of_namespaces_are_accepted(client, namespace):
    response = client.get(f"/api/monitoring/reporter/{namespace}.yaml")
    assert response.status_code == 422


def test_it_counts_the_pods_of_the_app_but_not_itself(places, monkeypatch):
    found = [[pod("api", True, 2)], [metric("api", "250m", "128Mi")]]
    read = Mock(side_effect=found)
    monkeypatch.setattr(reporter, "read_cluster", read)
    assert reporter.observe("checkout") == {
        "pod_count": 1,
        "ready_pods": 1,
        "workload_count": 1,
        "ready_workloads": 1,
        "container_restarts": 3,
        "cpu_cores": 0.25,
        "memory_mib": 128.0,
    }
    pods, metrics = [call.args[0] for call in read.call_args_list]
    others = "app.kubernetes.io/name%21%3Dopsforge-reporter"
    assert pods == f"/api/v1/namespaces/checkout/pods?labelSelector={others}"
    assert metrics == "/apis/metrics.k8s.io/v1beta1/namespaces/checkout/pods"


@pytest.mark.parametrize("failure", [_refusal(404), URLError("down"), ValueError()])
def test_a_cluster_without_metrics_still_reports_its_pods(monkeypatch, failure):
    read = Mock(side_effect=[[pod("api", False, 0)], failure])
    monkeypatch.setattr(reporter, "read_cluster", read)
    report = reporter.observe("checkout")
    assert report["pod_count"] == 1
    assert report["cpu_cores"] is None
    assert report["memory_mib"] is None


def owned(name, ready, kind, owner, **labels):
    reference = {"kind": kind, "name": owner, "controller": True}
    return pod(name, ready, 0, ownerReferences=[reference], labels=labels)


def test_it_counts_the_parts_of_the_app_without_their_names(monkeypatch):
    old, new = {"pod-template-hash": "5d8"}, {"pod-template-hash": "7f9"}
    pods = [
        owned("api-5d8-a", True, "ReplicaSet", "api-5d8", **old),
        owned("api-7f9-b", False, "ReplicaSet", "api-7f9", **new),
        owned(
            "web-6c4-c", False, "ReplicaSet", "web-6c4", **{"pod-template-hash": "6c4"}
        ),
        owned("postgres-0", True, "StatefulSet", "postgres"),
        owned("migrate-x", False, "Job", "migrate"),
        pod("debug", False, 0),
    ]
    monkeypatch.setattr(reporter, "read_cluster", Mock(side_effect=[pods, []]))
    report = reporter.observe("checkout")
    assert (report["workload_count"], report["ready_workloads"]) == (4, 2)
    assert "postgres" not in json.dumps(report)


def test_a_pod_that_has_ended_changes_nothing(monkeypatch):
    evicted = pod("api-old", False, 7)
    evicted["status"]["phase"] = "Failed"
    found = [[pod("api", True, 0), evicted], [metric("api", "250m", "128Mi")]]
    monkeypatch.setattr(reporter, "read_cluster", Mock(side_effect=found))
    report = reporter.observe("checkout")
    assert (report["pod_count"], report["ready_pods"]) == (1, 1)
    assert (report["cpu_cores"], report["memory_mib"]) == (0.25, 128.0)


@pytest.mark.parametrize(("ready", "cpu"), [(False, 0.25), (True, None)])
def test_only_a_ready_pod_has_to_be_measured(ready, cpu):
    pods = [pod("api", True, 0), pod("worker", ready, 0)]
    measured = reporter.usage(pods, [metric("api", "250m", "128Mi")], "checkout")
    assert measured[0] == cpu


def test_it_runs_the_same_python_as_the_server():
    dockerfile = Path(__file__).parents[2] / "Dockerfile"
    assert f"FROM {IMAGE}\n" in dockerfile.read_text()


def test_the_cluster_is_asked_with_its_own_token_and_certificate(places, monkeypatch):
    trusted = Mock(return_value=ssl.create_default_context())
    opener = MagicMock()
    opener.open.return_value.__enter__.return_value = io.StringIO('{"items": [1]}')
    monkeypatch.setattr(reporter.ssl, "create_default_context", trusted)
    monkeypatch.setattr(reporter, "build_opener", Mock(return_value=opener))
    assert reporter.read_cluster("/api/v1/pods") == [1]
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://kubernetes.default.svc/api/v1/pods"
    assert request.get_header("Authorization") == "Bearer cluster"
    assert trusted.call_args.kwargs["cafile"].endswith("account/ca.crt")


def test_a_replaced_token_is_used_without_a_restart(places, monkeypatch):
    sent = Mock()
    monkeypatch.setattr(reporter, "observe", Mock(return_value={"pod_count": 0}))
    monkeypatch.setattr(reporter, "send", sent)
    assert reporter.report_once() == reporter.ACCEPTED
    (places / "token").write_text("second")
    assert reporter.report_once() == reporter.ACCEPTED
    assert [call.args[1] for call in sent.call_args_list] == ["first", "second"]
    assert sent.call_args.args[::2] == (ADDRESS, {"pod_count": 0})
    reporter.observe.assert_called_with("checkout")


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (_refusal(401), "OpsForge does not know this token."),
        (_refusal(429), "OpsForge did not accept the report"),
        (URLError("down"), "OpsForge cannot be reached"),
    ],
)
def test_it_says_what_goes_wrong(places, monkeypatch, failure, text):
    monkeypatch.setattr(reporter, "observe", Mock(return_value={}))
    monkeypatch.setattr(reporter, "send", Mock(side_effect=failure))
    assert reporter.report_once().startswith(text)


def test_it_says_when_it_may_not_read_the_pods(places, monkeypatch):
    monkeypatch.setattr(reporter, "read_cluster", Mock(side_effect=_refusal(403)))
    assert reporter.report_once().startswith("The pods cannot be read")


def test_a_token_never_leaves_without_encryption():
    with pytest.raises(ValueError, match="HTTPS"):
        reporter.send("http://opsforge.example", "first", {})


def test_it_reports_every_minute_and_sooner_after_a_failure(monkeypatch, capsys):
    answers = [reporter.ACCEPTED, reporter.ACCEPTED, "Down", reporter.ACCEPTED]
    monkeypatch.setattr(reporter, "report_once", Mock(side_effect=answers))
    sleep = Mock(side_effect=[None, None, None, KeyboardInterrupt])
    monkeypatch.setattr(reporter.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        reporter.main()
    assert [call.args[0] for call in sleep.call_args_list] == [60, 60, 30, 60]
    said = capsys.readouterr().out.splitlines()
    assert said == [reporter.ACCEPTED, "Down", reporter.ACCEPTED]


def test_the_installed_reporter_sends_what_the_server_takes(
    client, places, admin_token, monkeypatch
):
    """From the pods of the cluster to the numbers on the page."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    created = client.post("/api/projects", headers=headers, json=PROJECT)
    connection = f"/api/monitoring/projects/{created.json()['data']['id']}"
    connection = f"{connection}/external-connection"
    issued = client.post(connection, headers=headers).json()["data"]["token"]

    def deliver(url, token, report):
        response = client.post(
            url.removeprefix("https://opsforge.example"),
            headers={"Authorization": f"Bearer {token}"},
            content=json.dumps(report),
        )
        assert response.status_code == 200

    address = ADDRESS.replace("/7/", f"/{created.json()['data']['id']}/")
    (places / "token").write_text(issued)
    (places / "url").write_text(address)
    found = [[pod("api", True, 2)], [metric("api", "250m", "128Mi")]]
    monkeypatch.setattr(reporter, "read_cluster", Mock(side_effect=found))
    monkeypatch.setattr(reporter, "send", deliver)
    assert reporter.report_once() == reporter.ACCEPTED
    status = client.get(connection, headers=headers).json()["data"]
    assert status["mode"] == "live"
    assert status["snapshot"]["container_restarts"] == 3


PROJECT = {
    "name": "Shop",
    "app_type": "backend",
    "deployment_type": "kubernetes",
    "environment": "dev",
}
