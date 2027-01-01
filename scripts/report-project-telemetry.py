#!/usr/bin/env python3
"""Send a single namespace-scoped Kubernetes observation to OpsForge over HTTPS."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from decimal import InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import URLError
from urllib.request import build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.cluster_reporter import (
    NoRedirect,
    active_pods,
    observation,
    send,
    serialize,
    usage,
)

NAMESPACE = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
POD_NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
LOG_TAIL = 50
LOG_BYTES = 12_288
REPORT_BYTES = 24 * 1024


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
    report = observation(pods, cpu, memory)
    port = os.environ.get("OPSFORGE_HTTP_PROMETHEUS_PORT")
    if port is not None:
        from urllib.request import ProxyHandler

        from project_http_metrics import collect_http_metrics

        # The local Prometheus query must not use proxies or forward the reporter token.
        opener = build_opener(ProxyHandler({}), NoRedirect())
        report.update(collect_http_metrics(port, namespace, opener))
    return report


def log_rows(raw):
    # Use exactly the server's best-effort secret screening, without dependencies.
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
