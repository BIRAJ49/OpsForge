"""Report the pods of one namespace to OpsForge every minute.

OpsForge hands out this file as it is, and it runs in the cluster of the user. So it needs
nothing but Python. `scripts/report-project-telemetry.py` counts with the same functions.
"""

import json
import re
import ssl
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

NAME = "opsforge-reporter"
NAME_LABEL = "app.kubernetes.io/name"
SETTINGS = Path("/etc/opsforge")
ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
CLUSTER = "https://kubernetes.default.svc"
EVERY_SECONDS = 60
# A failed report is sent again before OpsForge calls the last one too old.
AGAIN_SECONDS = 30
ACCEPTED = "Reports are accepted."
QUANTITY = re.compile(r"(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)([a-zA-Z]*)")
SCALES = {
    "": Decimal(1),
    "n": Decimal("1e-9"),
    "u": Decimal("1e-6"),
    "m": Decimal("1e-3"),
    "k": Decimal(1000),
    "M": Decimal(1000) ** 2,
    "G": Decimal(1000) ** 3,
    "T": Decimal(1000) ** 4,
    "Ki": Decimal(1024),
    "Mi": Decimal(1024) ** 2,
    "Gi": Decimal(1024) ** 3,
    "Ti": Decimal(1024) ** 4,
}


# Kubernetes keeps such pods for a while, for example evicted ones. Nothing runs in them.
ENDED = ("Succeeded", "Failed")


class NoRedirect(HTTPRedirectHandler):
    """A redirect must not carry a token to another place."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def quantity(value):
    match = QUANTITY.fullmatch(value)
    if not match or match[2] not in SCALES:
        raise ValueError("Unsupported metric quantity")
    return Decimal(match[1]) * SCALES[match[2]]


def active_pods(pods, namespace):
    if any(pod["metadata"].get("namespace") != namespace for pod in pods):
        raise ValueError("Unexpected pod namespace")
    return [
        pod
        for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
        and pod.get("status", {}).get("phase") not in ENDED
    ]


def is_ready(pod):
    return any(
        item["type"] == "Ready" and item["status"] == "True"
        for item in pod.get("status", {}).get("conditions", [])
    )


def restart_count(pod):
    status = pod.get("status", {})
    return sum(
        container["restartCount"]
        for field in ("containerStatuses", "initContainerStatuses")
        for container in status.get(field, [])
    )


def workload(pod):
    """What keeps a pod running, such as a Deployment. A job is no part of the running app."""
    meta = pod["metadata"]
    owner = next(
        (item for item in meta.get("ownerReferences", []) if item.get("controller")),
        {"kind": "Pod", "name": meta["name"]},
    )
    if owner["kind"] == "Job":
        return None
    # A new version of a Deployment has another ReplicaSet, named after its pods.
    version = meta.get("labels", {}).get("pod-template-hash", "")
    return owner["kind"], owner["name"].removesuffix(f"-{version}")


def pod_usage(pod, metric):
    """CPU and memory of one pod, or None while a container is not measured."""
    containers = metric["containers"] if metric else []
    expected = {container["name"] for container in pod["spec"]["containers"]}
    if not expected or expected - {container["name"] for container in containers}:
        return None
    return [
        sum(quantity(container["usage"][resource]) for container in containers)
        for resource in ("cpu", "memory")
    ]


def usage(pods, metrics, namespace):
    """Add up the measured pods. Without a ready one the sum would look like a drop."""
    if not pods:
        return None, None
    if any(item["metadata"].get("namespace") != namespace for item in metrics):
        raise ValueError("Unexpected metrics namespace")
    by_name = {item["metadata"]["name"]: item for item in metrics}
    found = [
        (pod, pod_usage(pod, by_name.get(pod["metadata"]["name"]))) for pod in pods
    ]
    measured = [used for _, used in found if used]
    if not measured or any(is_ready(pod) for pod, used in found if not used):
        return None, None
    cpu, memory = (sum(values) for values in zip(*measured))
    return float(round(cpu, 6)), float(round(memory / SCALES["Mi"], 3))


def observation(pods, cpu, memory):
    ready = [pod for pod in pods if is_ready(pod)]
    return {
        "pod_count": len(pods),
        "ready_pods": len(ready),
        "workload_count": len({workload(pod) for pod in pods} - {None}),
        "ready_workloads": len({workload(pod) for pod in ready} - {None}),
        "container_restarts": sum(restart_count(pod) for pod in pods),
        "cpu_cores": cpu,
        "memory_mib": memory,
    }


def serialize(report):
    return json.dumps(report, ensure_ascii=False, allow_nan=False).encode()


def send(url, token, report):
    if not url.startswith("https://"):
        raise ValueError("Reports are only sent over HTTPS")
    request = Request(
        url,
        method="POST",
        data=serialize(report),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            # Cloudflare turns away the name that Python gives itself.
            "User-Agent": NAME,
        },
    )
    with build_opener(HTTPSHandler(), NoRedirect()).open(
        request, timeout=10
    ) as response:
        if response.status != 200:
            raise ValueError("Telemetry report was not accepted")


def read_cluster(path):
    # Kubernetes replaces the token from time to time, so it is read again for every question.
    token = (ACCOUNT / "token").read_text().strip()
    trusted = ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt"))
    request = Request(CLUSTER + path, headers={"Authorization": f"Bearer {token}"})
    with build_opener(HTTPSHandler(context=trusted), NoRedirect()).open(
        request, timeout=10
    ) as response:
        return json.load(response)["items"]


def observe(namespace):
    others = quote(f"{NAME_LABEL}!={NAME}")
    found = read_cluster(f"/api/v1/namespaces/{namespace}/pods?labelSelector={others}")
    pods = active_pods(found, namespace)
    try:
        metrics = read_cluster(
            f"/apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods"
        )
        cpu, memory = usage(pods, metrics, namespace)
    except (OSError, KeyError, ValueError, InvalidOperation):
        # Not every cluster measures its pods.
        cpu, memory = None, None
    return observation(pods, cpu, memory)


def report_once():
    """Send one report and say how it went."""
    try:
        report = observe((ACCOUNT / "namespace").read_text().strip())
    except (OSError, KeyError, ValueError) as error:
        return f"The pods cannot be read: {error}"
    try:
        # A new token arrives in these files without a restart.
        url, token = (
            (SETTINGS / name).read_text().strip() for name in ("url", "token")
        )
        send(url, token, report)
    except HTTPError as error:
        if error.code == 401:
            return "OpsForge does not know this token. Create a new one on the Monitoring page and run its command."
        return f"OpsForge did not accept the report: {error}"
    except (OSError, ValueError) as error:
        return f"OpsForge cannot be reached: {error}"
    return ACCEPTED


def main():
    said = None
    while True:
        message = report_once()
        if message != said:
            print(message, flush=True)
            said = message
        time.sleep(EVERY_SECONDS if message == ACCEPTED else AGAIN_SECONDS)


if __name__ == "__main__":
    main()
