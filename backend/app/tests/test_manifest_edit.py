import pytest
import yaml
from fastapi import HTTPException

from app.services.manifest_edit_service import (
    ABOVE_MAXIMUM,
    UNSUPPORTED,
    WORKLOAD_MISSING,
    scale_workload,
)

NAMESPACE = "tenant"
DEPLOYMENT = """\
# Owned by the web team.
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop-backend
  namespace: tenant
spec:
  replicas: 2  # raise before a sale
  selector:
    matchLabels: {app: shop-backend}
"""
AUTOSCALER = """\
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: shop-backend
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: shop-backend
  minReplicas: 2
  maxReplicas: 8
"""
INGRESS = "kind: Ingress\nmetadata:\n  name: shop\nspec: {}\n"


def scale(replicas=4, **files):
    named = {f"k8s/{name}.yaml": content for name, content in files.items()}
    return scale_workload(named, NAMESPACE, "shop-backend", replicas)


def test_only_the_number_changes():
    changed = scale(web=DEPLOYMENT, other=INGRESS)
    assert changed == {
        "k8s/web.yaml": DEPLOYMENT.replace("replicas: 2 ", "replicas: 4 ")
    }


def test_autoscaler_minimum_follows_in_a_file_with_several_documents():
    combined = f"{INGRESS}---\n{AUTOSCALER}"
    changed = scale(web=DEPLOYMENT, hpa=combined)
    assert changed["k8s/hpa.yaml"] == combined.replace(
        "minReplicas: 2", "minReplicas: 4"
    )
    assert "replicas: 4  # raise" in changed["k8s/web.yaml"]


def test_missing_values_are_added_in_place():
    plain = DEPLOYMENT.replace("  replicas: 2  # raise before a sale\n", "")
    changed = scale(web=plain)["k8s/web.yaml"]
    assert yaml.safe_load(changed)["spec"] == {
        **yaml.safe_load(plain)["spec"],
        "replicas": 4,
    }
    assert changed.startswith("# Owned by the web team.\n")
    # With an autoscaler and no declared count, only the autoscaler changes.
    floor = AUTOSCALER.replace("  minReplicas: 2\n", "")
    both = scale(web=plain, hpa=floor)
    assert list(both) == ["k8s/hpa.yaml"]
    assert yaml.safe_load(both["k8s/hpa.yaml"])["spec"]["minReplicas"] == 4


def test_windows_line_endings_and_quoted_numbers_survive():
    content = DEPLOYMENT.replace("replicas: 2 ", 'replicas: "2" ').replace("\n", "\r\n")
    changed = scale(web=content)["k8s/web.yaml"]
    assert changed == content.replace('"2"', "4")


def test_unchanged_count_returns_no_files():
    assert scale(2, web=DEPLOYMENT, hpa=AUTOSCALER) == {}


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"web": INGRESS}, WORKLOAD_MISSING),
        ({"web": DEPLOYMENT, "copy": DEPLOYMENT}, WORKLOAD_MISSING),
        (
            {"web": DEPLOYMENT.replace("namespace: tenant", "namespace: other")},
            WORKLOAD_MISSING,
        ),
        ({"web": DEPLOYMENT.replace("name: shop-backend", "name: [")}, UNSUPPORTED),
        (
            {"web": DEPLOYMENT.replace("replicas: 2", "replicas: 2\n  replicas: 3")},
            UNSUPPORTED,
        ),
        ({"web": DEPLOYMENT.replace("replicas: 2", "replicas: {}")}, UNSUPPORTED),
        ({"web": DEPLOYMENT.replace("replicas: 2", "replicas:")}, UNSUPPORTED),
        (
            {"web": DEPLOYMENT.split("spec:")[0] + "spec: {paused: false}\n"},
            UNSUPPORTED,
        ),
        ({"web": DEPLOYMENT.split("spec:")[0] + "spec: {}\n"}, UNSUPPORTED),
        ({"web": DEPLOYMENT.split("spec:")[0] + "spec: none\n"}, UNSUPPORTED),
        (
            {
                "web": DEPLOYMENT.replace(
                    "replicas: 2", "minReadySeconds: &n 2\n  replicas: *n"
                )
            },
            UNSUPPORTED,
        ),
        (
            {"web": DEPLOYMENT, "hpa": AUTOSCALER.replace("s: 8", "s: 3")},
            ABOVE_MAXIMUM,
        ),
        (
            {"web": DEPLOYMENT, "hpa": AUTOSCALER.replace("  maxReplicas: 8\n", "")},
            ABOVE_MAXIMUM,
        ),
    ],
)
def test_unclear_manifests_are_left_for_github(files, message):
    with pytest.raises(HTTPException) as failure:
        scale(**files)
    assert (failure.value.status_code, failure.value.detail) == (409, message)
