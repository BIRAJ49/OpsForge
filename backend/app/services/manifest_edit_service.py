"""Change single values in Kubernetes manifests and keep the rest as written."""

from collections import defaultdict

import yaml
from fastapi import HTTPException

UNSUPPORTED = "Manifests need a manual change in GitHub"
WORKLOAD_MISSING = "Deployment not found in the tracked manifests"
ABOVE_MAXIMUM = "Replica count exceeds the autoscaler maximum"

Edit = tuple[int, int, str]


def _documents(content: str) -> list[yaml.MappingNode]:
    try:
        # An alias shares one value between several places, so editing it is not local.
        if any(
            isinstance(event, yaml.AliasEvent)
            for event in yaml.parse(content, Loader=yaml.SafeLoader)
        ):
            raise HTTPException(409, UNSUPPORTED)
        nodes = list(yaml.compose_all(content, Loader=yaml.SafeLoader))
    except (yaml.YAMLError, RecursionError) as exc:
        raise HTTPException(409, UNSUPPORTED) from exc
    return [node for node in nodes if isinstance(node, yaml.MappingNode)]


def _child(node: yaml.Node | None, *path: str) -> yaml.Node | None:
    for key in path:
        if not isinstance(node, yaml.MappingNode):
            return None
        matches = [value for name, value in node.value if name.value == key]
        if len(matches) > 1:
            raise HTTPException(409, UNSUPPORTED)
        node = matches[0] if matches else None
    return node


def _text(node: yaml.Node | None, *path: str) -> str | None:
    found = _child(node, *path)
    return found.value if isinstance(found, yaml.ScalarNode) else None


def _matches(document: yaml.Node, kind: str, namespace: str) -> bool:
    return _text(document, "kind") == kind and _text(
        document, "metadata", "namespace"
    ) in (None, namespace)


def _set_number(mapping: yaml.Node | None, key: str, number: int) -> Edit | None:
    """The text edit that gives a mapping this number, or None when it has it."""
    if not isinstance(mapping, yaml.MappingNode) or not mapping.value:
        raise HTTPException(409, UNSUPPORTED)
    node = _child(mapping, key)
    if node is None and not mapping.flow_style:
        start = mapping.value[0][0].start_mark
        return start.index, start.index, f"{key}: {number}\n{' ' * start.column}"
    if not isinstance(node, yaml.ScalarNode) or not node.value:
        raise HTTPException(409, UNSUPPORTED)
    if node.value == str(number):
        return None
    return node.start_mark.index, node.end_mark.index, str(number)


def _apply(content: str, edits: list[Edit]) -> str:
    # Work backwards so that earlier positions stay valid.
    for start, end, text in sorted(edits, reverse=True):
        content = content[:start] + text + content[end:]
    return content


def _workload_specs(files: dict[str, str], namespace: str, workload: str):
    deployments, autoscalers = [], []
    for path, content in files.items():
        if workload not in content:
            continue
        for document in _documents(content):
            spec = _child(document, "spec")
            if _matches(document, "Deployment", namespace):
                if _text(document, "metadata", "name") == workload:
                    deployments.append((path, spec))
            elif (
                _matches(document, "HorizontalPodAutoscaler", namespace)
                and _text(spec, "scaleTargetRef", "kind") == "Deployment"
                and _text(spec, "scaleTargetRef", "name") == workload
            ):
                autoscalers.append((path, spec))
    return deployments, autoscalers


def scale_workload(
    files: dict[str, str], namespace: str, workload: str, replicas: int
) -> dict[str, str]:
    """Return the changed files for one Deployment and the autoscalers that target it."""
    deployments, autoscalers = _workload_specs(files, namespace, workload)
    if len(deployments) != 1:
        raise HTTPException(409, WORKLOAD_MISSING)
    edits = defaultdict(list)
    for path, spec in autoscalers:
        maximum = _text(spec, "maxReplicas") or ""
        if not maximum.isdecimal() or replicas > int(maximum):
            raise HTTPException(409, ABOVE_MAXIMUM)
        edits[path].append(_set_number(spec, "minReplicas", replicas))
    path, spec = deployments[0]
    # Without a declared count the autoscaler alone decides; do not add a second owner.
    if not autoscalers or _child(spec, "replicas") is not None:
        edits[path].append(_set_number(spec, "replicas", replicas))
    return {
        path: _apply(files[path], [edit for edit in found if edit])
        for path, found in edits.items()
        if any(found)
    }
