#!/usr/bin/env python3
"""Send a single namespace-scoped Kubernetes observation to OpsForge over HTTPS."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener
from urllib.error import URLError

NAMESPACE = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
POD_NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
LOG_TAIL = 50
LOG_BYTES = 12_288
REPORT_BYTES = 24 * 1024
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


def kubectl_output(context, namespace, args):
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
    return result.stdout


def kubectl(context, namespace, args):
    return json.loads(kubectl_output(context, namespace, args))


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


def serialize(report):
    return json.dumps(report, ensure_ascii=False, allow_nan=False).encode()


def log_rows(raw):
    # Use exactly the server's best-effort secret screening, without dependencies.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.services.chatbot.redaction import redact_log_messages

    lines = raw.decode("utf-8", errors="replace").splitlines()
    timestamps = []
    messages = []
    for line in lines:
        stamp, separator, message = line.partition(" ")
        try:
            timestamp = datetime.fromisoformat(stamp)
            if not separator or timestamp.tzinfo is None:
                raise ValueError("Invalid log timestamp")
        except ValueError:
            timestamp = None
        timestamps.append(timestamp)
        messages.append(message if timestamp else line)
    rows = []
    truncated = len(raw) >= LOG_BYTES or len(lines) >= LOG_TAIL
    for timestamp, message in zip(
        timestamps, redact_log_messages(messages), strict=True
    ):
        if timestamp is None:
            truncated = True
            continue
        truncated |= len(message) > 1000
        rows.append({"timestamp": timestamp.isoformat(), "message": message[:1000]})
    return rows[-LOG_TAIL:], truncated


def collect_logs(context, namespace, pod, container, previous=False, minutes=15):
    if not POD_NAME.fullmatch(pod) or not NAMESPACE.fullmatch(container):
        raise ValueError("Invalid pod or container")
    selected = kubectl(context, namespace, ["get", "pod", pod, "-o", "json"])
    metadata = selected["metadata"]
    names = {
        item["name"]
        for field in ("containers", "initContainers")
        for item in selected["spec"].get(field, [])
    }
    if (
        metadata.get("namespace") != namespace
        or metadata.get("name") != pod
        or container not in names
    ):
        raise ValueError("Unexpected log source")
    raw = kubectl_output(
        context,
        namespace,
        [
            "logs",
            pod,
            f"--container={container}",
            "--timestamps=true",
            f"--tail={LOG_TAIL}",
            f"--limit-bytes={LOG_BYTES}",
            f"--since={minutes}m",
            f"--previous={str(previous).lower()}",
        ],
    )
    if len(raw) > LOG_BYTES * 2:
        raise ValueError("Log output exceeds collection limit")
    rows, truncated = log_rows(raw)
    report = {
        "pod": pod,
        "container": container,
        "previous": previous,
        "truncated": truncated,
        "rows": rows,
    }
    while len(serialize(report)) > REPORT_BYTES:
        report["rows"].pop(0)
        report["truncated"] = True
    return report


def endpoint(base, project_id, kind="snapshots"):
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
        or kind not in ("snapshots", "logs")
    ):
        raise ValueError(
            "Use the OpsForge HTTPS API base ending in /api and a valid project ID"
        )
    return f"{base.rstrip('/')}/monitoring/external/{project_id}/{kind}"


def send(url, token, snapshot):
    request = Request(
        url,
        method="POST",
        data=serialize(snapshot),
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
    parser.add_argument("--log-pod", help="Explicit pod to report logs from")
    parser.add_argument(
        "--log-container", help="Explicit container to report logs from"
    )
    parser.add_argument(
        "--previous", action="store_true", help="Report the previous container instance"
    )
    parser.add_argument("--log-minutes", type=int, choices=(5, 15, 60), default=15)
    args = parser.parse_args()
    log_mode = args.log_pod is not None and args.log_container is not None
    if not log_mode and (args.log_pod or args.log_container or args.previous):
        parser.error("Log reporting requires both --log-pod and --log-container")
    token = os.environ.get("OPSFORGE_TELEMETRY_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        parser.error("Provide the project's token via OPSFORGE_TELEMETRY_TOKEN")
    if not NAMESPACE.fullmatch(args.namespace):
        parser.error("Invalid Kubernetes namespace")
    try:
        if log_mode:
            url = endpoint(args.api_base, args.project_id, "logs")
            report = collect_logs(
                args.context,
                args.namespace,
                args.log_pod,
                args.log_container,
                args.previous,
                args.log_minutes,
            )
        else:
            url = endpoint(args.api_base, args.project_id)
            report = collect(args.context, args.namespace)
        send(url, token, report)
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
