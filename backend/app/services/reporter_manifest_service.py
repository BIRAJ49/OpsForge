"""What a user applies to let their own cluster report to OpsForge."""

import hashlib
from functools import lru_cache
from pathlib import Path

import yaml

from app.cluster_reporter import NAME, NAME_LABEL, SETTINGS
from app.cluster_reporter import __file__ as program_path

# The same one as in the Dockerfile of the server. Without the digest it could change later.
IMAGE = (
    "python:3.12-alpine3.24"
    "@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
)
PROGRAM = "reporter.py"
PROGRAM_FOLDER = "/app"
NOBODY = 65534


class _Text(str):
    """A text that keeps its lines in the YAML, so that people can read it before they apply it."""


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(
    _Text,
    lambda dumper, text: dumper.represent_scalar(
        "tag:yaml.org,2002:str", text, style="|"
    ),
)


def _container() -> dict:
    return {
        "name": "reporter",
        "image": IMAGE,
        "command": ["python", "-I", f"{PROGRAM_FOLDER}/{PROGRAM}"],
        "resources": {
            "requests": {"cpu": "10m", "memory": "32Mi"},
            "limits": {"cpu": "200m", "memory": "128Mi"},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "volumeMounts": [
            {"name": "program", "mountPath": PROGRAM_FOLDER, "readOnly": True},
            {"name": "settings", "mountPath": str(SETTINGS), "readOnly": True},
        ],
    }


def _pod(program: str) -> dict:
    return {
        "metadata": {
            "labels": {NAME_LABEL: NAME},
            # A new version of the program starts a new pod.
            "annotations": {
                "opsforge/program": hashlib.sha256(program.encode()).hexdigest()[:16]
            },
        },
        "spec": {
            "serviceAccountName": NAME,
            "terminationGracePeriodSeconds": 1,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": NOBODY,
                "runAsGroup": NOBODY,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [_container()],
            "volumes": [
                {"name": "program", "configMap": {"name": NAME}},
                {"name": "settings", "secret": {"secretName": NAME}},
            ],
        },
    }


@lru_cache(maxsize=64)
def reporter_manifest(namespace: str) -> str:
    """The reporter for one namespace. Its token comes from a Secret that the user creates."""
    program = Path(program_path).read_text(encoding="utf-8")
    about = {
        "metadata": {
            "name": NAME,
            "namespace": namespace,
            "labels": {NAME_LABEL: NAME},
        }
    }
    access = "rbac.authorization.k8s.io"
    objects = [
        {"apiVersion": "v1", "kind": "ServiceAccount", **about},
        {
            "apiVersion": f"{access}/v1",
            "kind": "Role",
            **about,
            "rules": [
                {
                    "apiGroups": ["", "metrics.k8s.io"],
                    "resources": ["pods"],
                    "verbs": ["list"],
                }
            ],
        },
        {
            "apiVersion": f"{access}/v1",
            "kind": "RoleBinding",
            **about,
            "roleRef": {"apiGroup": access, "kind": "Role", "name": NAME},
            "subjects": [
                {"kind": "ServiceAccount", "name": NAME, "namespace": namespace}
            ],
        },
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            **about,
            "data": {PROGRAM: _Text(program)},
        },
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            **about,
            "spec": {
                "replicas": 1,
                "strategy": {"type": "Recreate"},
                "selector": {"matchLabels": {NAME_LABEL: NAME}},
                "template": _pod(program),
            },
        },
    ]
    documents = [
        yaml.dump(item, Dumper=_Dumper, sort_keys=False, width=1000) for item in objects
    ]
    return "---\n".join(documents)
