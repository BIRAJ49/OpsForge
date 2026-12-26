#!/usr/bin/env python3
"""Send a single namespace-scoped Kubernetes observation to OpsForge over HTTPS."""

import argparse
import json
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener
from urllib.error import URLError

NAMESPACE = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
QUANTITY = re.compile(r"([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)([a-zA-Z]*)")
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


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def quantity(value):
    match = QUANTITY.fullmatch(value)
    if not match or match[2] not in SCALES:
        raise ValueError("Unsupported metric quantity")
    return Decimal(match[1]) * SCALES[match[2]]


def kubectl(context, namespace, args):
    result = subprocess.run(
        [
            "kubectl",
            f"--context={context}",
            f"--namespace={namespace}",
            "--request-timeout=8s",
            *args,
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return json.loads(result.stdout)


def active_pods(pods, namespace):
    if any(pod["metadata"].get("namespace") != namespace for pod in pods):
        raise ValueError("Unexpected pod namespace")
    return [
        pod
        for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
        and pod.get("status", {}).get("phase") != "Succeeded"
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


def usage(pods, metrics, namespace):
    """Never represent incomplete usage observations as measured zero."""
    names = {pod["metadata"]["name"]: pod for pod in pods}
    if not names:
        return None, None
    if any(item["metadata"].get("namespace") != namespace for item in metrics):
        raise ValueError("Unexpected metrics namespace")
    by_name = {item["metadata"]["name"]: item for item in metrics}
    if not names.keys() <= by_name.keys():
        return None, None
    cpu, memory = Decimal(0), Decimal(0)
    for name, pod in names.items():
        containers = by_name[name]["containers"]
        expected = {container["name"] for container in pod["spec"]["containers"]}
        reported = {container["name"] for container in containers}
        if not expected or not expected <= reported:
            return None, None
        for container in containers:
            cpu += quantity(container["usage"]["cpu"])
            memory += quantity(container["usage"]["memory"])
    return float(round(cpu, 6)), float(round(memory / SCALES["Mi"], 3))


def collect(context, namespace):
    pods = active_pods(
        kubectl(context, namespace, ["get", "pods", "-o", "json"])["items"], namespace
    )
    cpu, memory = None, None
    try:
        metrics = kubectl(
            context,
            namespace,
            [
                "get",
                "--raw",
                f"/apis/metrics.k8s.io/v1beta1/namespaces/{namespace}/pods",
            ],
        )
        cpu, memory = usage(pods, metrics["items"], namespace)
    except (subprocess.SubprocessError, KeyError, ValueError, InvalidOperation):
        # Metrics API access/availability is optional; pod observations are still useful.
        pass
    report = {
        "pod_count": len(pods),
        "ready_pods": sum(is_ready(pod) for pod in pods),
        "container_restarts": sum(restart_count(pod) for pod in pods),
        "cpu_cores": cpu,
        "memory_mib": memory,
    }
    port = os.environ.get("OPSFORGE_HTTP_PROMETHEUS_PORT")
    if port is not None:
        from urllib.request import ProxyHandler

        from project_http_metrics import collect_http_metrics

        # The local Prometheus query must not use proxies or forward the reporter token.
        opener = build_opener(ProxyHandler({}), NoRedirect())
        report.update(collect_http_metrics(port, namespace, opener))
    return report


def endpoint(base, project_id):
    url = urlsplit(base)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or url.path.rstrip("/") != "/api"
        or project_id <= 0
    ):
        raise ValueError(
            "Use the OpsForge HTTPS API base ending in /api and a valid project ID"
        )
    return f"{base.rstrip('/')}/monitoring/external/{project_id}/snapshots"


def send(url, token, snapshot):
    request = Request(
        url,
        method="POST",
        data=json.dumps(snapshot, allow_nan=False).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    # Default TLS certificate verification; do not forward a credential on redirect.
    with build_opener(HTTPSHandler(), NoRedirect()).open(
        request, timeout=10
    ) as response:
        if response.status != 200:
            raise ValueError("Telemetry report was not accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Explicit kubectl context")
    parser.add_argument(
        "--namespace", required=True, help="Only the deployed project's namespace"
    )
    parser.add_argument(
        "--api-base", required=True, help="OpsForge HTTPS API URL ending in /api"
    )
    parser.add_argument("--project-id", required=True, type=int)
    args = parser.parse_args()
    token = os.environ.get("OPSFORGE_TELEMETRY_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        parser.error("Provide the project's token via OPSFORGE_TELEMETRY_TOKEN")
    if not NAMESPACE.fullmatch(args.namespace):
        parser.error("Invalid Kubernetes namespace")
    try:
        url = endpoint(args.api_base, args.project_id)
        send(url, token, collect(args.context, args.namespace))
    except (
        OSError,
        URLError,
        subprocess.SubprocessError,
        KeyError,
        ValueError,
        InvalidOperation,
    ):
        print(
            "Report failed; check cluster access, project token, HTTPS endpoint and report interval.",
            file=sys.stderr,
        )
        return 1
    print("Project telemetry report accepted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
