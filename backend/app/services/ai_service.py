import json
import logging
import re
import time
from collections import Counter
from pathlib import PurePosixPath
from threading import Lock
from typing import Any, Callable

import httpx
import yaml

from app.core.config import settings
from app.core.logging import log_failure
from app.services.chatbot.redaction import redact

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
FREE_MODELS_KEPT_SECONDS = 6 * 60 * 60
FREE_MODELS_RETRY_SECONDS = 60

SECRET_PATTERNS = [
    re.compile(r"(?i)(password|token|secret|api[_-]?key|authorization)\s*[:=]\s*\S+"),
    re.compile(
        r"(?i)(aws_access_key_id|aws_secret_access_key|github_token)\s*[:=]\s*\S+"
    ),
    re.compile(r"(?i)(database_url|redis_url)\s*[:=]\s*\S+"),
]

GENERATED_SECRET_VALUE = re.compile(
    r"""(?P<assignment>(?:password|token|secret|api[_-]?key|authorization|"""
    r"""aws_access_key_id|aws_secret_access_key|database_url|redis_url)["']?[ \t]*[:=][ \t]*)"""
    r"""(?P<value>"(?:\\.|[^"\\\r\n])*"|'[^'\r\n]*'|\$\{\{[^}\r\n]*\}\}|\$\{[^}\r\n]*\}|[^\s'"\]},]+)""",
    re.IGNORECASE,
)
NODE_RUN_SCRIPT = re.compile(
    r"\b(?:npm|pnpm|yarn)\s+run(?:-script)?\s+['\"]?([\w:-]+)"
    r'|"(?:npm|pnpm|yarn)"\s*,\s*"run(?:-script)?"\s*,\s*"([\w:-]+)"'
)
DOCKER_EXPOSE = re.compile(r"(?im)^[ \t]*EXPOSE[ \t]+([^\r\n#]+)")
DOCKER_NPM_CI = re.compile(
    r'(?im)^[ \t]*RUN[ \t]+(?:npm[ \t]+ci\b|\[\s*"npm"\s*,\s*"ci")'
)
DOCKER_COPY_LINE = re.compile(r"(?i)^[ \t]*(?:COPY|ADD)[ \t]+\S")
NUMBER_DOT_RUN = re.compile(r"[0-9.]+")
PRERELEASE_PART = re.compile(r"[0-9A-Za-z_-]+")
NAMESPACE_MANIFEST_PATH = "k8s/namespace.yaml"
GUIDE_PATHS = ("README.md", "DEPLOYMENT.md")
COMPOSE_RESTART_POLICIES = ("no", "always", "on-failure", "unless-stopped")
LEVEL_CHOICES = "low|medium|high"
JSON_ONLY_INSTRUCTION = "Return compact valid JSON only."


def _semver_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in NUMBER_DOT_RUN.finditer(text):
        raw = match.group(0)
        core = raw.rstrip(".")
        if core.startswith(".") or ".." in core or len(core.split(".")) != 3:
            continue
        prerelease = "" if raw.endswith(".") else _semver_prerelease(text, match.end())
        tokens.add(f"{core}-{prerelease}" if prerelease else core)
    return tokens


def _semver_prerelease(text: str, pos: int) -> str:
    if pos >= len(text) or text[pos] != "-":
        return ""
    parts: list[str] = []
    cursor = pos + 1
    while part := PRERELEASE_PART.match(text, cursor):
        parts.append(part.group(0))
        cursor = part.end()
        if cursor >= len(text) or text[cursor] != ".":
            break
        cursor += 1
    return ".".join(parts)


def _rewrite_docker_copy_dot(content: str) -> str:
    updated = []
    for line in content.split("\n"):
        carriage = "\r" if line.endswith("\r") else ""
        body = line[:-1] if carriage else line
        if (
            len(body) > 2
            and body.endswith((" .", "\t."))
            and DOCKER_COPY_LINE.match(body[:-2])
        ):
            body = f"{body[:-1]}./"
        updated.append(f"{body}{carriage}")
    return "\n".join(updated)


def sanitize_ai_text(value: str) -> str:
    text = redact(value or "")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(lambda match: f"{match.group(1)}=********", text)
    return text[:6000]


def _split_models(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _ask_for_free_models() -> tuple[str, ...]:
    try:
        response = httpx.get(OPENROUTER_MODELS_URL, timeout=10)
        response.raise_for_status()
        models = response.json().get("data", [])
        return tuple(
            model["id"]
            for model in models
            if str(model.get("id", "")).endswith(":free")
        )
    except Exception as exc:
        log_failure("Model discovery unavailable", exc)
        return ()


class _FreeModels:
    """The free models of OpenRouter. After a failed lookup it soon asks again."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._names: tuple[str, ...] = ()
        self._ask_at = 0.0

    def names(self) -> tuple[str, ...]:
        if not settings.OPENROUTER_USE_FREE_FALLBACKS:
            return ()
        # Files are refined at the same time, and one lookup is enough for all of them.
        with self._lock:
            if time.monotonic() >= self._ask_at:
                found = _ask_for_free_models()
                wait = FREE_MODELS_KEPT_SECONDS if found else FREE_MODELS_RETRY_SECONDS
                self._names = found or self._names
                self._ask_at = time.monotonic() + wait
            return self._names


_free_models = _FreeModels()


def _openrouter_model_candidates() -> list[str]:
    candidates = [
        settings.OPENROUTER_MODEL,
        *_split_models(settings.OPENROUTER_FALLBACK_MODELS),
        *_free_models.names(),
    ]
    seen = set()
    unique = []
    for model in candidates:
        if model and model not in seen:
            seen.add(model)
            unique.append(model)
    return unique[: max(settings.OPENROUTER_MAX_MODEL_ATTEMPTS, 1)]


def ai_runtime_status() -> dict[str, Any]:
    return {
        "enabled": settings.AI_ENABLED,
        "provider": settings.AI_PROVIDER,
    }


def _provider() -> str:
    return settings.AI_PROVIDER.strip().lower()


def _extract_json(content: str) -> dict[str, Any] | None:
    content = (content or "").strip()
    content = re.sub(r"^```(?:json)?", "", content, flags=re.IGNORECASE).strip()
    content = re.sub(r"```$", "", content).strip()
    try:
        parsed = json.loads(content)
        if isinstance(parsed, str):
            parsed = json.loads(parsed.strip().strip("`"))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", content or "", re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, str):
            parsed = json.loads(parsed.strip().strip("`"))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        inner_match = re.search(
            r"\{.*\}",
            match.group(0).replace("\\n", "\n").replace('\\"', '"'),
            re.DOTALL,
        )
        if not inner_match:
            return None
        try:
            parsed = json.loads(inner_match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _clean_ai_field(value: Any, *, limit: int = 900) -> str:
    text = sanitize_ai_text(str(value or "")).strip()
    text = re.sub(r"^```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"```$", "", text).strip()
    text = re.sub(r"^\s*[-*]\s*", "", text)
    return text[:limit].strip()


def _normalize_ai_fix(payload: dict[str, Any], *, model: str) -> dict[str, Any]:
    likely_cause = _clean_ai_field(
        payload.get("likely_cause") or payload.get("root_cause"), limit=500
    )
    suggested_fix = _clean_ai_field(
        payload.get("suggested_fix") or payload.get("fix"), limit=900
    )
    recommended_command = _clean_ai_field(
        payload.get("recommended_command") or payload.get("command"), limit=300
    )
    return {
        "likely_cause": likely_cause,
        "suggested_fix": suggested_fix,
        "recommended_command": recommended_command,
        "severity": str(payload.get("severity") or "").strip().title(),
        "confidence": str(payload.get("confidence") or "medium").strip().lower(),
        "ai_assisted": True,
        "ai_provider": _provider(),
        "ai_model": model,
    }


def _normalize_detailed_kubernetes_fix(
    payload: dict[str, Any], *, model: str
) -> dict[str, Any]:
    return {
        "likely_cause": _clean_ai_field(
            payload.get("likely_cause") or payload.get("root_cause"), limit=700
        ),
        "suggested_fix": _clean_ai_field(
            payload.get("suggested_fix") or payload.get("fix"), limit=1200
        ),
        "recommended_command": _clean_ai_field(
            payload.get("recommended_command") or payload.get("command"), limit=500
        ),
        "patch_preview": _clean_ai_field(
            payload.get("patch_preview") or payload.get("yaml_patch"), limit=1400
        ),
        "evidence_used": [
            _clean_ai_field(item, limit=240)
            for item in (payload.get("evidence_used") or [])
            if _clean_ai_field(item, limit=240)
        ][:6],
        "risk_level": str(payload.get("risk_level") or "medium").strip().lower(),
        "safe_to_execute": payload.get("safe_to_execute") is True
        and _provider() != "self_hosted",
        "confidence": str(payload.get("confidence") or "medium").strip().lower(),
        "ai_provider": _provider(),
        "ai_model": model,
    }


def _normalize_project_profile(
    payload: dict[str, Any], fallback_profile: dict[str, Any], *, model: str
) -> dict[str, Any]:
    profile = {
        **fallback_profile,
        **{
            key: value
            for key, value in payload.items()
            if key
            in {
                "project_type",
                "frontend",
                "backend",
                "databases",
                "cache",
                "environment_variables",
                "notes",
            }
        },
    }
    profile["frontend"] = {
        **(fallback_profile.get("frontend") or {}),
        **(profile.get("frontend") or {}),
    }
    profile["backend"] = {
        **(fallback_profile.get("backend") or {}),
        **(profile.get("backend") or {}),
    }
    profile["databases"] = [
        str(item).strip()
        for item in (profile.get("databases") or [])
        if str(item).strip()
    ][:8]
    profile["cache"] = [
        str(item).strip() for item in (profile.get("cache") or []) if str(item).strip()
    ][:8]
    profile["environment_variables"] = [
        str(item).strip()
        for item in (profile.get("environment_variables") or [])
        if str(item).strip()
    ][:80]
    profile["notes"] = [
        _clean_ai_field(item, limit=260)
        for item in (profile.get("notes") or [])
        if _clean_ai_field(item, limit=260)
    ][:8]
    profile["confidence"] = (
        str(payload.get("confidence") or fallback_profile.get("confidence") or "medium")
        .strip()
        .lower()
    )
    profile["ai_assisted"] = True
    profile["ai_provider"] = _provider()
    profile["ai_model"] = model
    return profile


def _kubernetes_resource_ids(content: str) -> Counter[tuple[str, str, str, str]]:
    resources: Counter[tuple[str, str, str, str]] = Counter()
    for document in yaml.safe_load_all(content):
        if document is None:
            continue
        if not isinstance(document, dict) or not isinstance(
            document.get("metadata"), dict
        ):
            raise ValueError("Expected a Kubernetes resource with metadata")
        metadata = document["metadata"]
        version = document.get("apiVersion")
        kind = document.get("kind")
        name = metadata.get("name")
        namespace = metadata.get("namespace", "")
        if not all(
            isinstance(field, str) and field for field in (version, kind, name)
        ) or not isinstance(namespace, str):
            raise ValueError("Expected a named Kubernetes resource")
        resources[(version, kind, name, namespace)] += 1
    return resources


def _normalize_docker_file(
    content: str, template: str, path: str, analysis: dict[str, Any]
) -> str | None:
    content = _rewrite_docker_copy_dot(content)
    packages = analysis.get("node_packages", {})
    package = packages.get(PurePosixPath(path).parent.as_posix())
    if package is None:
        return content
    scripts = {
        shell or exec_form for shell, exec_form in NODE_RUN_SCRIPT.findall(content)
    }
    expected_ports = set(" ".join(DOCKER_EXPOSE.findall(template)).split())
    actual_ports = set(" ".join(DOCKER_EXPOSE.findall(content)).split())
    if (
        scripts.difference(package["scripts"])
        or actual_ports != expected_ports
        or (DOCKER_NPM_CI.search(template) and not DOCKER_NPM_CI.search(content))
    ):
        return None
    return content


def _valid_readme_file(content: str, template: str) -> bool:
    declared_dependencies = template.partition("## Declared Node dependencies\n")[
        2
    ].partition("\n\n")[0]
    return not (
        "\\n" in content
        or _semver_tokens(content).difference(_semver_tokens(template))
        or not set(declared_dependencies.splitlines()).issubset(content.splitlines())
    )


def _normalize_kubernetes_file(
    content: str,
    template: str,
    path: str,
    diagnostics: dict[str, Any] | None,
) -> str | None:
    try:
        expected = _kubernetes_resource_ids(template)
        if not expected:
            return None
        actual = _kubernetes_resource_ids(content)
        if actual != expected:
            if path != NAMESPACE_MANIFEST_PATH or not _only_namespace_name_changed(
                content, template
            ):
                return None
            _set_diagnostics(diagnostics, namespace_name_corrected=True)
            return template
        if path == NAMESPACE_MANIFEST_PATH and yaml.safe_load(
            content
        ) != yaml.safe_load(template):
            _set_diagnostics(diagnostics, namespace_metadata_reset=True)
            return template
    except (ValueError, yaml.YAMLError):
        return None
    return content


def _normalize_generated_file(
    payload: dict[str, Any],
    fallback_spec: dict[str, str],
    analysis: dict[str, Any],
    diagnostics: dict[str, Any] | None,
) -> dict[str, str] | None:
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip() or len(content) > 40_000:
        return None
    template = fallback_spec["content"]
    file_type = fallback_spec["file_type"]
    if file_type == "env":
        # Generated environment files are authoritative. Accept only a response
        # that preserves every setting, and never publish model-written comments.
        return (
            fallback_spec
            if _env_setting_lines(content) == _env_setting_lines(template)
            else None
        )
    content = GENERATED_SECRET_VALUE.sub(_mask_generated_value, content)
    path = fallback_spec["file_path"]
    if file_type == "docker":
        content = _normalize_docker_file(content, template, path, analysis)
    elif file_type == "compose" and not _valid_compose(content, template):
        return None
    elif path in GUIDE_PATHS and not _valid_readme_file(content, template):
        return None
    elif file_type == "kubernetes" and _provider() == "self_hosted":
        content = _normalize_kubernetes_file(content, template, path, diagnostics)
    if content is None:
        return None
    return {**fallback_spec, "content": content}


def _env_setting_lines(content: str) -> list[str]:
    return [
        line
        for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _mask_generated_value(match: re.Match) -> str:
    value = match["value"]
    quote = value[0] if value[0] in "\"'" else ""
    if re.fullmatch(r"\$\{\{\s*[\w.]+\s*\}\}|\$\{\w+\}|\$\w+", value.strip("\"'")):
        return match[0]
    return f"{match['assignment']}{quote}replace-with-secure-value{quote}"


def _valid_compose(content: str, template: str) -> bool:
    try:
        expected = yaml.safe_load(
            GENERATED_SECRET_VALUE.sub(_mask_generated_value, template)
        )
        candidate = yaml.safe_load(content)
    except yaml.YAMLError:
        return False
    if not isinstance(candidate, dict) or candidate.keys() != expected.keys():
        return False
    if any(candidate[key] != expected[key] for key in expected if key != "services"):
        return False
    services = candidate["services"]
    expected_services = expected["services"]
    if not isinstance(services, dict) or services.keys() != expected_services.keys():
        return False
    return all(
        _compose_service_matches(service, expected_services[name])
        for name, service in services.items()
    )


def _compose_service_matches(service: Any, expected: Any) -> bool:
    if not isinstance(service, dict):
        return False
    normalized = dict(service)
    if normalized.pop("restart", "no") not in COMPOSE_RESTART_POLICIES:
        return False
    build = normalized.get("build")
    if (
        isinstance(build, dict)
        and build.keys() <= {"context", "dockerfile"}
        and build.get("dockerfile", "Dockerfile") == "Dockerfile"
    ):
        # Only the default Dockerfile may be written in the short form.
        normalized["build"] = build.get("context")
    return normalized == expected


def _only_namespace_name_changed(content: str, template: str) -> bool:
    actual = yaml.safe_load(content)
    expected = yaml.safe_load(template)
    if (expected.get("apiVersion"), expected.get("kind")) != ("v1", "Namespace"):
        return False
    return actual == {**expected, "metadata": {"name": actual["metadata"]["name"]}}


def _fallback_text_ai_fix(
    content: str, rule_analysis: dict[str, Any], *, model: str
) -> dict[str, Any] | None:
    clean = _clean_ai_field(content, limit=1200)
    if clean.startswith("{") or '"suggested_fix"' in clean or '"likely_cause"' in clean:
        suggested = re.search(r'"suggested_fix"\s*:\s*"([^"]+)"', clean)
        cause = re.search(r'"likely_cause"\s*:\s*"([^"]+)"', clean)
        command = re.search(r'"recommended_command"\s*:\s*"([^"]+)"', clean)
        clean = suggested.group(1) if suggested else clean
        if cause:
            rule_analysis = {**rule_analysis, "root_cause": cause.group(1)}
        if command:
            rule_analysis = {**rule_analysis, "recommended_command": command.group(1)}
    if not clean:
        return None
    return {
        "likely_cause": rule_analysis.get(
            "root_cause", "Kubernetes incident detected."
        ),
        "suggested_fix": clean[:1200],
        "recommended_command": rule_analysis.get(
            "recommended_command", "kubectl describe pod <pod> -n <namespace>"
        ),
        "severity": str(rule_analysis.get("severity", "medium")).title(),
        "confidence": "medium",
        "ai_assisted": True,
        "ai_provider": _provider(),
        "ai_model": model,
    }


AI_UNAVAILABLE = "AI assistance unavailable"
AI_TIME_BUDGET_EXCEEDED = "AI time budget exceeded"
MIN_AI_ATTEMPT_SECONDS = 2
RETRY_STATUSES = {400, 402, 404, 408, 409, 429, 500, 502, 503, 504}


def _set_diagnostics(diagnostics, **updates):
    if diagnostics is not None:
        diagnostics.update(updates)


def _ai_ready(diagnostics):
    _set_diagnostics(
        diagnostics, **ai_runtime_status(), attempted=False, last_error=None
    )
    provider = _provider()
    ready = settings.AI_ENABLED and (
        (provider == "openrouter" and bool(settings.OPENROUTER_API_KEY))
        or (
            provider == "self_hosted"
            and bool(settings.AI_MODEL_BASE_URL and settings.AI_MODEL_NAME)
        )
    )
    if not ready:
        _set_diagnostics(diagnostics, last_error=AI_UNAVAILABLE)
    return ready


def _request_model(model, prompt, system_prompt, temperature, max_tokens, timeout):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(prompt)},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if _provider() == "self_hosted":
        url = f"{settings.AI_MODEL_BASE_URL.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if settings.AI_MODEL_API_KEY:
            headers["Authorization"] = f"Bearer {settings.AI_MODEL_API_KEY}"
        payload["response_format"] = {"type": "json_object"}
    else:
        url = OPENROUTER_CHAT_URL
        headers = {
            "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": settings.FRONTEND_URL,
            "X-Title": settings.APP_NAME,
        }
    response = httpx.post(
        url,
        headers=headers,
        json=payload,
        timeout=timeout,
    )
    if response.status_code in RETRY_STATUSES:
        logging.getLogger(__name__).warning(
            "AI request returned %d", response.status_code
        )
        return None
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def ai_deadline() -> float:
    """When the models have to be done. All questions of one request share it."""
    return time.monotonic() + max(settings.AI_GENERATION_BUDGET_SECONDS, 1)


def _attempt_timeout(deadline: float) -> float | None:
    timeout = float(settings.AI_REQUEST_TIMEOUT_SECONDS)
    remaining = deadline - time.monotonic()
    return min(timeout, remaining) if remaining >= MIN_AI_ATTEMPT_SECONDS else None


def _suggest(
    prompt,
    system_prompt,
    temperature,
    max_tokens,
    normalize: Callable,
    diagnostics,
    deadline: float | None = None,
):
    if deadline is None:
        deadline = ai_deadline()
    models = (
        [settings.AI_MODEL_NAME]
        if _provider() == "self_hosted"
        else _openrouter_model_candidates()
    )
    for model in models:
        timeout = _attempt_timeout(deadline)
        if timeout is None:
            _set_diagnostics(diagnostics, last_error=AI_TIME_BUDGET_EXCEEDED)
            return None
        _set_diagnostics(diagnostics, attempted=True)
        try:
            content = _request_model(
                model, prompt, system_prompt, temperature, max_tokens, timeout
            )
            result = normalize(content, model) if content is not None else None
            if result:
                _set_diagnostics(diagnostics, last_error=None, selected_model=model)
                return result
        except httpx.TimeoutException as exc:
            log_failure("AI timeout", exc)
        except Exception as exc:
            log_failure("AI request failed", exc)
        _set_diagnostics(diagnostics, last_error=AI_UNAVAILABLE)
    return None


def suggest_kubernetes_fix(
    incident: dict[str, Any],
    rule_analysis: dict[str, Any],
    diagnostics: dict[str, Any] | None = None,
    deadline: float | None = None,
) -> dict[str, Any] | None:
    if not _ai_ready(diagnostics):
        return None

    sanitized_events = [
        sanitize_ai_text(event) for event in incident.get("events", [])[:8]
    ]
    user_prompt = {
        "task": "Suggest a concise Kubernetes incident fix.",
        "constraints": [
            "Do not invent secrets.",
            "Do not ask to expose secret values.",
            "Prefer safe kubectl read commands and targeted restart/rollout commands.",
            "Return JSON only.",
        ],
        "incident": {
            "pod_name": incident.get("pod_name"),
            "namespace": incident.get("namespace"),
            "status": incident.get("status"),
            "phase": incident.get("phase"),
            "ready": incident.get("ready"),
            "restarts": incident.get("restarts"),
            "events": sanitized_events,
        },
        "rule_based_analysis": rule_analysis,
        "required_json_shape": {
            "likely_cause": "string",
            "suggested_fix": "string",
            "recommended_command": "string",
            "severity": "Low|Medium|High|Critical",
            "confidence": LEVEL_CHOICES,
        },
    }

    def normalize(content, model):
        parsed = _extract_json(content)
        if not parsed:
            return _fallback_text_ai_fix(content, rule_analysis, model=model)
        normalized = _normalize_ai_fix(parsed, model=model)
        return (
            normalized
            if normalized["likely_cause"] and normalized["suggested_fix"]
            else None
        )

    return _suggest(
        user_prompt,
        "You are a senior Kubernetes SRE. Return only compact valid JSON with practical remediation.",
        0.2,
        700,
        normalize,
        diagnostics,
        deadline,
    )


def suggest_detailed_kubernetes_fix(
    evidence: dict[str, Any],
    rule_analysis: dict[str, Any],
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not _ai_ready(diagnostics):
        return None

    user_prompt = {
        "task": "Analyze this Kubernetes pod failure evidence and suggest a safe remediation.",
        "constraints": [
            JSON_ONLY_INSTRUCTION,
            "Do not invent secrets or ask for secret values.",
            "Prefer read-only investigation commands unless evidence strongly supports a targeted restart, rollout undo, image fix, or config fix.",
            "If a YAML patch is risky or unclear, leave patch_preview empty and set safe_to_execute false.",
            "Use exact resource names and namespaces from evidence.",
        ],
        "evidence": evidence,
        "rule_based_analysis": rule_analysis,
        "required_json_shape": {
            "likely_cause": "string",
            "suggested_fix": "string",
            "recommended_command": "string",
            "patch_preview": "string",
            "evidence_used": ["string"],
            "risk_level": LEVEL_CHOICES,
            "safe_to_execute": "boolean",
            "confidence": LEVEL_CHOICES,
        },
    }

    def normalize(content, model):
        parsed = _extract_json(content)
        if not parsed:
            return None
        normalized = _normalize_detailed_kubernetes_fix(parsed, model=model)
        return (
            normalized
            if normalized["likely_cause"] and normalized["suggested_fix"]
            else None
        )

    return _suggest(
        user_prompt,
        "You are a senior Kubernetes SRE. Return only valid JSON with safe, practical remediation.",
        0.15,
        1000,
        normalize,
        diagnostics,
    )


def suggest_project_profile(
    static_analysis: dict[str, Any],
    fallback_profile: dict[str, Any],
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not _ai_ready(diagnostics):
        return None

    safe_analysis = {
        "detected_project_type": static_analysis.get("detected_project_type"),
        "detected_stack": static_analysis.get("detected_stack"),
        "frontend_path": static_analysis.get("frontend_path"),
        "backend_path": static_analysis.get("backend_path"),
        "package_manager": static_analysis.get("package_manager"),
        "build_commands": static_analysis.get("build_commands"),
        "start_commands": static_analysis.get("start_commands"),
        "detected_ports": static_analysis.get("detected_ports"),
        "detected_databases": static_analysis.get("detected_databases"),
        "detected_cache": static_analysis.get("detected_cache"),
        "detected_env_var_names": sorted(
            (static_analysis.get("detected_env_vars") or {}).keys()
        ),
        "existing_devops_files": static_analysis.get("existing_devops_files"),
        "missing_devops_files": static_analysis.get("missing_devops_files"),
        "file_count": static_analysis.get("file_count"),
        "important_files": static_analysis.get("important_files", [])[:30],
    }
    user_prompt = {
        "task": "Refine this DevOps project profile for accurate Docker, Compose, CI/CD, Kubernetes, and Argo CD generation.",
        "constraints": [
            JSON_ONLY_INSTRUCTION,
            "Do not invent secrets or secret values.",
            "Use empty strings for unknown commands instead of guessing risky commands.",
            "Prefer commands that work from the detected frontend/backend root directories.",
            "Preserve detected root paths unless evidence strongly says otherwise.",
        ],
        "static_analysis": safe_analysis,
        "fallback_profile": fallback_profile,
        "required_json_shape": {
            "project_type": "frontend|backend|fullstack|unknown",
            "confidence": LEVEL_CHOICES,
            "frontend": {
                "enabled": "boolean",
                "framework": "string",
                "root": "string",
                "package_manager": "string",
                "install_command": "string",
                "build_command": "string",
                "start_command": "string",
                "output_dir": "string",
                "port": "number",
            },
            "backend": {
                "enabled": "boolean",
                "framework": "string",
                "root": "string",
                "package_manager": "string",
                "install_command": "string",
                "start_command": "string",
                "health_path": "string",
                "port": "number",
            },
            "databases": ["string"],
            "cache": ["string"],
            "environment_variables": ["string"],
            "notes": ["string"],
        },
    }

    def normalize(content, model):
        parsed = _extract_json(content)
        if not parsed:
            return None
        normalized = _normalize_project_profile(parsed, fallback_profile, model=model)
        return (
            normalized
            if normalized.get("frontend") or normalized.get("backend")
            else None
        )

    return _suggest(
        user_prompt,
        "You are a senior platform engineer. Return only valid JSON for a deployable project profile.",
        0.1,
        1400,
        normalize,
        diagnostics,
    )


def suggest_generated_file_content(
    spec: dict[str, str],
    project_context: dict[str, Any],
    analysis_context: dict[str, Any],
    diagnostics: dict[str, Any] | None = None,
    deadline: float | None = None,
) -> dict[str, str] | None:
    if spec.get("file_type") == "env":
        # Environment settings are deterministic. Do not spend model time
        # rediscovering them or let a model modify defaults or credentials.
        _set_diagnostics(
            diagnostics,
            **ai_runtime_status(),
            attempted=False,
            last_error=None,
            skipped_reason="environment_template_preserved",
        )
        return None
    if not _ai_ready(diagnostics):
        return None

    fallback_spec = {
        key: spec[key] for key in ("file_name", "file_path", "file_type", "content")
    }
    user_prompt = {
        "task": "Improve this generated DevOps file for the analyzed project.",
        "constraints": [
            JSON_ONLY_INSTRUCTION,
            "Keep the same file_path, file_name, and file_type.",
            "Return only one file in the content field.",
            "Do not invent secret values.",
            "Use placeholders such as replace-with-secure-value for secrets.",
            "Keep commands practical for the detected project paths and package managers.",
            "Prefer safe defaults for Docker, Compose, Kubernetes, Helm, Argo CD, Terraform, GitHub Actions, and docs.",
        ],
        "project": project_context,
        "analysis": analysis_context,
        "file": fallback_spec,
        "required_json_shape": {
            "content": "string",
        },
    }

    path = spec["file_path"]
    if spec["file_type"] == "docker":
        user_prompt["constraints"].append(
            "Use only npm scripts declared for this Docker build context. When no build "
            "script exists, install dependencies and run the existing start command without a build or dist stage. "
            "Keep the template's install command and container port."
        )
    elif spec["file_type"] == "compose":
        user_prompt["constraints"].append(
            "Keep the template's Compose settings. Improve its comments without adding service fields. "
            "Use only environment variables and services already in the template."
        )
    elif path == NAMESPACE_MANIFEST_PATH:
        user_prompt["constraints"].append(
            f"Return a single v1 Namespace with metadata.name exactly {project_context.get('namespace')}. "
            "Do not add labels or annotations. Keep the supplied manifest if it already specifies that namespace."
        )
    elif path in GUIDE_PATHS:
        user_prompt["constraints"].append(
            "Preserve the Declared Node dependencies section exactly. Use only versions supplied "
            "in the template. Do not invent measurements, project features, or deployment results."
        )

    def normalize(content, _model):
        parsed = _extract_json(content)
        return (
            _normalize_generated_file(
                parsed, fallback_spec, analysis_context, diagnostics
            )
            if parsed
            else None
        )

    return _suggest(
        user_prompt,
        "You are a senior DevOps engineer. Return only valid JSON for one generated file.",
        0.12,
        2200,
        normalize,
        diagnostics,
        deadline,
    )
