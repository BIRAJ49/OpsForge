"""Content-bound approval and provenance contracts.

Collector flags are not approvals. Only an independently reviewed manifest can
authorize a particular normalized document or training case.
"""

import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.chatbot import ModelAnswer
from app.services.chatbot.redaction import _SECRET_STRUCTURE, redact
from app.services.secret_scanner_service import scan_text_for_secrets

MAX_DOCUMENT_CHARS = 60_000
MAX_RECORD_BYTES = 512_000
LICENSES = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "0BSD",
        "CC0-1.0",
        "CC-BY-4.0",
        "LicenseRef-Operator-Owned",
    }
)
Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:/-]+$")
]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
DocKind = Literal[
    "documentation", "runbook", "configuration_example", "troubleshooting_case"
]
Split = Literal["train", "knowledge", "validation", "test"]
RISKY_CONFIGURATION = re.compile(
    r"(?im)^\s*(?:privileged|hostNetwork|hostPID|hostIPC|allowPrivilegeEscalation)\s*:\s*true\b"
    r"|\b(?:curl|wget)\b[^\n]*\|\s*(?:sudo\s+)?(?:sh|bash)\b"
)
SENSITIVE_PATH = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.[^/]+)?|kubeconfig|id_rsa|credentials(?:\.[^/]+)?)(?:$|/)"
)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stable_hash(value: dict) -> str:
    return sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    )


def has_secret(value: str, path: str = "") -> bool:
    """Conservative defense-in-depth, not a guarantee of credential detection."""
    if redact(value) != value or _SECRET_STRUCTURE.search(value):
        return True
    _, warnings = scan_text_for_secrets(value, path)
    return bool(warnings)


def validate_uri(value: str) -> str:
    if len(value) > 700 or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid source URI")
    url = urlsplit(value)
    if url.scheme == "https":
        if not url.hostname or url.username or url.password or url.query:
            raise ValueError(
                "Source URL must be HTTPS without credentials or query parameters"
            )
    elif url.scheme == "repo":
        if (
            url.netloc != "opsforge"
            or not url.path.startswith("/docs/")
            or ".." in url.path.split("/")
            or url.query
        ):
            raise ValueError("Internal source must be an OpsForge documentation path")
    else:
        raise ValueError("Unsupported source URI scheme")
    if has_secret(value):
        raise ValueError("Source URI contains sensitive text")
    return value


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_uri: str
    source_revision: Annotated[str, StringConstraints(min_length=1, max_length=160)]
    license_spdx: str
    lineage_group: Identifier

    @field_validator("source_uri")
    @classmethod
    def source_url(cls, value):
        return validate_uri(value)

    @field_validator("source_revision")
    @classmethod
    def version_is_pinned(cls, value):
        if value.casefold() in {
            "latest",
            "main",
            "master",
            "head",
            "unknown",
            "unversioned",
        } or has_secret(value):
            raise ValueError("Require a pinned source revision or version")
        return value

    @field_validator("license_spdx")
    @classmethod
    def allowed_license(cls, value):
        if value not in LICENSES:
            raise ValueError("License outside the approved allowlist")
        return value


class KnowledgeDocument(Provenance):
    schema_version: Literal[1] = 1
    document_id: Identifier
    title: Annotated[str, StringConstraints(min_length=1, max_length=160)]
    kind: DocKind
    domain: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    split: Split
    validation: Literal["documented", "static_only", "unverified_case", "verified_fix"]
    content: Annotated[
        str, StringConstraints(min_length=1, max_length=MAX_DOCUMENT_CHARS)
    ]
    content_sha256: Digest
    artifact_path: Annotated[str, StringConstraints(max_length=500)] | None = None
    validation_reference: Annotated[str, StringConstraints(max_length=700)] | None = (
        None
    )

    def _validate_kind(self):
        allowed = {
            "configuration_example": {"static_only"},
            "documentation": {"documented"},
            "runbook": {"documented"},
            "troubleshooting_case": {"unverified_case", "verified_fix"},
        }
        if self.validation not in allowed[self.kind]:
            raise ValueError("Invalid validation status for document kind")
        if self.validation_reference:
            validate_uri(self.validation_reference)
        if self.validation == "verified_fix" and not self.validation_reference:
            raise ValueError("Verified case requires a validation source")

    def _validate_content_safety(self):
        if self.artifact_path and SENSITIVE_PATH.search(self.artifact_path):
            raise ValueError("Sensitive artifact path")
        metadata = (
            self.title,
            self.domain,
            self.document_id,
            self.lineage_group,
            self.artifact_path or "",
        )
        if any(has_secret(value) for value in metadata) or has_secret(
            self.content, self.artifact_path or self.title
        ):
            raise ValueError("Possible sensitive material")
        if self.kind == "configuration_example" and RISKY_CONFIGURATION.search(
            self.content
        ):
            raise ValueError(
                "High-risk configuration needs separate remediation review"
            )

    @model_validator(mode="after")
    def integrity(self):
        if not self.content.strip() or sha256(self.content) != self.content_sha256:
            raise ValueError("Content hash mismatch")
        self._validate_kind()
        self._validate_content_safety()
        return self

    def fingerprint(self):
        return stable_hash(self.model_dump(mode="json"))


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: Digest
    reviewed_by: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    reviewed_at: datetime
    license_spdx: str
    license_notice: Annotated[str, StringConstraints(min_length=1, max_length=32_000)]
    rights_basis: Literal["permissive_license", "operator_owned"]
    visibility: Literal["shared_approved"]
    approved_for_retrieval: bool = False
    approved_for_training: bool = False

    @model_validator(mode="after")
    def review_complete(self):
        if self.reviewed_at.tzinfo is None:
            raise ValueError("Review timestamp requires a timezone")
        if self.license_spdx not in LICENSES:
            raise ValueError("Unsupported license")
        if not (self.approved_for_retrieval or self.approved_for_training):
            raise ValueError("Explicit usage approval required")
        if self.license_spdx == "LicenseRef-Operator-Owned":
            if self.rights_basis != "operator_owned":
                raise ValueError("Operator-owned material requires ownership approval")
        elif self.rights_basis != "permissive_license":
            raise ValueError("External material requires license approval")
        if has_secret(self.license_notice) or has_secret(self.reviewed_by):
            raise ValueError("Approval contains possible sensitive material")
        return self


def approved(record, approval: Approval | None, *, training=False):
    return bool(
        approval
        and approval.fingerprint == record.fingerprint()
        and approval.license_spdx == record.license_spdx
        and (
            approval.approved_for_training
            if training
            else approval.approved_for_retrieval
        )
        and (
            record.license_spdx != "LicenseRef-Operator-Owned"
            or record.source_uri.startswith("repo://opsforge/docs/")
        )
    )


class TrainingEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    source_type: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    status: Literal["ok", "partial", "unavailable"]
    origin: Literal[
        "synthetic", "reviewed_historical", "approved_knowledge", "stored_records"
    ]
    content: Annotated[str, StringConstraints(max_length=3000)]


class TrainingCase(Provenance):
    """Separate chatbot SFT schema, never used for existing AI task formats."""

    schema_version: Literal[1] = 1
    case_id: Identifier
    split: Literal["train", "validation", "test"]
    task: Literal[
        "file_explanation",
        "file_repair",
        "deployment",
        "ci",
        "gitops",
        "kubernetes",
        "monitoring",
        "logs",
        "security",
        "clarification",
    ]
    question: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    evidence: list[TrainingEvidence] = Field(max_length=8)
    answer: ModelAnswer
    verification: Literal["synthetic", "reviewed", "verified_fix", "unverified"]
    validation_reference: Annotated[str, StringConstraints(max_length=700)] | None = (
        None
    )

    def _validate_evidence(self):
        ids = [e.id for e in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate evidence IDs")
        allowed = {e.id for e in self.evidence if e.status in {"ok", "partial"}}
        if not set(self.answer.evidence_ids).issubset(allowed):
            raise ValueError("Answer references unavailable or missing evidence")
        if self.validation_reference:
            validate_uri(self.validation_reference)
        if self.verification != "verified_fix":
            return
        if not self.validation_reference or not self.answer.evidence_ids:
            raise ValueError(
                "A verified fix requires evidence and a validation reference"
            )
        if any(e.origin == "synthetic" for e in self.evidence):
            raise ValueError("Synthetic data cannot establish a verified fix")

    @model_validator(mode="after")
    def validate_case(self):
        self._validate_evidence()
        values = (
            self.question,
            self.answer.answer,
            *self.answer.missing_evidence,
            *(e.content for e in self.evidence),
        )
        if any(has_secret(value) for value in values):
            raise ValueError("Possible sensitive material")
        return self

    def fingerprint(self):
        return stable_hash(self.model_dump(mode="json"))
