"""Offline knowledge preparation, approval, FTS5 build and retrieval evaluation.

Run from backend/ with python -m app.services.chatbot.knowledge.pipeline.
No network access, no writes to the application database, no automatic approval.
"""

import argparse
import gzip
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from app.services.chatbot.knowledge.contracts import (
    MAX_RECORD_BYTES,
    Approval,
    KnowledgeDocument,
    TrainingCase,
    approved,
    has_secret,
    sha256,
)
from app.services.chatbot.knowledge.index import (
    SCHEMA_VERSION,
    initialize,
    insert_document,
    search,
)

MAX_ROWS = 250_000
MAX_DOCUMENTS = 100_000


def _read_file(filename):
    opener = gzip.open if filename.suffix == ".gz" else open
    with opener(filename, "rb") as source:
        while line := source.readline(MAX_RECORD_BYTES + 1):
            if len(line) > MAX_RECORD_BYTES:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_RECORD_BYTES + 1)
                yield None
                continue
            try:
                row = json.loads(line)
                yield row if isinstance(row, dict) else None
            except ValueError:
                yield None


def read_rows(paths):
    """Stream bounded JSONL or JSONL.GZ; malformed records are represented as None."""
    count = 0
    for filename in paths:
        for row in _read_file(Path(filename)):
            count += 1
            if count > MAX_ROWS:
                raise ValueError("Input record limit exceeded")
            yield row


OUTPUT_ROOT_ENV = "OPSMIND_KNOWLEDGE_OUTPUT_ROOT"
OUTPUT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _operator_output_root():
    configured = os.environ.get(OUTPUT_ROOT_ENV)
    if not configured:
        raise ValueError(f"Set {OUTPUT_ROOT_ENV} to a dedicated existing directory")
    root = Path(configured)
    if not root.is_absolute():
        raise ValueError("Knowledge output root must be absolute")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Knowledge output root must be a directory")
    details = root.stat()
    if details.st_uid != os.getuid() or details.st_mode & 0o022:
        raise ValueError(
            "Knowledge output root must be operator-owned and not group/world writable"
        )
    return root


def _output_name(path, root):
    requested = Path(path)
    if not OUTPUT_NAME.fullmatch(requested.name) or ".." in requested.parts:
        raise ValueError("Invalid knowledge output filename")
    if requested.is_absolute():
        if requested.parent.resolve(strict=True) != root:
            raise ValueError(
                "Knowledge output must be directly inside the configured root"
            )
    elif requested.parent != Path("."):
        raise ValueError("Knowledge output must be a single filename")
    # Reject symlinks even in the trusted root, including dangling ones.
    if (root / requested.name).is_symlink():
        raise ValueError("Knowledge output cannot be a symlink")
    return requested.name


def validated_output_path(path):
    """Resolve paths against the operator-controlled root, never caller-chosen directories."""
    root = _operator_output_root()
    return root / _output_name(path, root)


@contextmanager
def atomic_output(path, *, replace=False):
    root = _operator_output_root()
    name = _output_name(path, root)
    target = root / name
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if target.exists() and not replace:
            raise FileExistsError(f"Output already exists: {name}")
        fd, raw = tempfile.mkstemp(prefix=f".{name}.", dir=root)
        os.close(fd)
        temporary = Path(raw)
        try:
            yield temporary
            # Only validated single filenames are published, relative to an
            # already-open trusted directory. Do not follow destination links.
            if replace:
                os.replace(
                    temporary.name, name, src_dir_fd=directory, dst_dir_fd=directory
                )
            else:
                os.link(
                    temporary.name,
                    name,
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
        finally:
            try:
                os.unlink(temporary.name, dir_fd=directory)
            except FileNotFoundError:
                pass
    finally:
        os.close(directory)


def write_report(path, data, replace=False):
    with atomic_output(path, replace=replace) as temporary:
        temporary.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


def _line(handle, data):
    handle.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")


def _unwrap(row):
    if not row:
        return None
    if "document" in row and isinstance(row["document"], dict):
        return row["document"]
    return row


def _legacy_file_values(row, field):
    output = row.get("output")
    if not isinstance(output, dict) or not isinstance(output.get("files"), list):
        return set()
    return {
        file[field]
        for file in output["files"][:32]
        if isinstance(file, dict) and isinstance(file.get(field), str)
    }


def _group_keys(row):
    lineage = row.get("lineage_group")
    repo = row.get("repo_url")
    source = row.get("source_uri")
    keys = {"source:" + url for url in _legacy_file_values(row, "source_url")}
    if isinstance(lineage, str) and lineage:
        keys.add("lineage:" + lineage)
        if "example_id" in row:
            keys.add("lineage:legacy-" + sha256(lineage)[:32])
    if isinstance(repo, str) and repo:
        keys.add("repo:" + repo.lower().removesuffix(".git").rstrip("/"))
    if isinstance(source, str) and source:
        keys.add("source:" + source)
    return keys


def _training_holdouts(paths):
    groups, hashes = set(), set()
    for raw in read_rows(paths):
        if not raw:
            raise ValueError("Invalid SFT holdout input")
        case = TrainingCase.model_validate(raw.get("case", raw))
        if "fingerprint" in raw and raw["fingerprint"] != case.fingerprint():
            raise ValueError("SFT holdout fingerprint mismatch")
        if case.split in {"validation", "test"}:
            groups.update(_group_keys(case.model_dump()))
            hashes.update(sha256(e.content) for e in case.evidence if e.content)
    return groups, hashes


def _content_hashes(row):
    values = _legacy_file_values(row, "sha256")
    if isinstance(row.get("content_sha256"), str):
        values.add(row["content_sha256"])
    return values


def _legacy_documents(row):
    """Normalize the older audited OpsForge artifact/SFT output schema.

    Raw EC2 single-file candidates or unknown formats are not silently accepted.
    No task instructions, application source, or assistant answer are indexed.
    """
    verification = row.get("verification") or {}
    flags = (
        "source_retrieved_at_pinned_commit",
        "archive_content_verified",
        "license_notice_content_verified",
        "syntax_checked",
    )
    if not all(verification.get(flag) is True for flag in flags):
        raise ValueError("Missing legacy integrity or syntax flags")
    if (
        not str(verification.get("credential_screen_v3", ""))
        .lower()
        .startswith("passed")
    ):
        raise ValueError("Missing legacy credential-screen pass")
    revision = row.get("commit_sha")
    if not isinstance(revision, str) or not re.fullmatch(
        r"[a-fA-F0-9]{40,64}", revision
    ):
        raise ValueError("Legacy record requires a pinned commit")
    if (
        not row.get("lineage_group")
        or not row.get("example_id")
        or not row.get("repo_url")
    ):
        raise ValueError("Legacy source lineage missing")
    files = (row.get("output") or {}).get("files")
    if not isinstance(files, list) or not files or len(files) > 32:
        raise ValueError("Legacy file list is invalid")
    for file in files:
        try:
            path, content = file["path"], file["content"]
            domain = row["artifact_type"]
            yield KnowledgeDocument(
                document_id="legacy-" + sha256(f"{row['example_id']}:{path}")[:32],
                title=f"{domain}: {path}"[:160],
                kind="configuration_example",
                domain=domain,
                split="train",
                validation="static_only",
                source_uri=file["source_url"],
                source_revision=revision,
                license_spdx=row["license_spdx"],
                lineage_group="legacy-" + sha256(row["lineage_group"])[:32],
                content=content,
                content_sha256=file["sha256"],
                artifact_path=path,
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            yield None


def _holdouts(inputs, heldout_cases):
    groups, hashes = _training_holdouts(heldout_cases)
    for raw in read_rows(inputs):
        row = _unwrap(raw)
        if row and row.get("split") in {"validation", "test"}:
            groups.update(_group_keys(row))
            hashes.update(_content_hashes(row))
    return groups, hashes


def _candidate_documents(row, counts, holdout_groups, holdout_hashes):
    if not row:
        counts["invalid_records"] += 1
        return []
    if row.get("split") not in {"train", "knowledge"}:
        counts["excluded_non_knowledge_split"] += 1
        return []
    if _group_keys(row) & holdout_groups or _content_hashes(row) & holdout_hashes:
        counts["excluded_heldout_lineage_or_content"] += 1
        return []
    try:
        if "document_id" in row:
            return [KnowledgeDocument.model_validate(row)]
        # Consume within the guard: legacy normalization is a generator.
        return list(_legacy_documents(row))
    except (ValueError, KeyError, TypeError, AttributeError):
        counts["invalid_records"] += 1
        return []


class DocumentRegistry:
    """Prevent conflicting stable IDs and duplicate content within a publication."""

    def __init__(self):
        self.ids = {}
        self.hashes = set()

    def register(self, document, fingerprint):
        prior = self.ids.get(document.document_id)
        if prior is not None and prior != fingerprint:
            raise ValueError("Conflicting document IDs; resolve before continuing")
        if prior or document.content_sha256 in self.hashes:
            return False
        if len(self.ids) >= MAX_DOCUMENTS:
            raise ValueError("Document limit exceeded")
        self.ids[document.document_id] = fingerprint
        self.hashes.add(document.content_sha256)
        return True


def prepare_documents(inputs, output, *, replace=False, heldout_cases=()):
    """Create review candidates; no approval is inferred from collector flags."""
    holdout_groups, holdout_hashes = _holdouts(inputs, heldout_cases)
    counts = Counter()
    registry = DocumentRegistry()
    with (
        atomic_output(output, replace=replace) as temporary,
        temporary.open("w", encoding="utf-8") as handle,
    ):
        for raw in read_rows(inputs):
            counts["source_records"] += 1
            for candidate in _candidate_documents(
                _unwrap(raw), counts, holdout_groups, holdout_hashes
            ):
                if candidate is None:
                    counts["invalid_documents"] += 1
                    continue
                fingerprint = candidate.fingerprint()
                if not registry.register(candidate, fingerprint):
                    counts["duplicates"] += 1
                    continue
                _line(
                    handle,
                    {
                        "fingerprint": fingerprint,
                        "document": candidate.model_dump(mode="json"),
                    },
                )
                counts["review_candidates"] += 1
    return dict(counts)


def load_approvals(path):
    entries = {}
    for raw in read_rows([path]):
        if not raw:
            raise ValueError("Invalid approval row")
        review = Approval.model_validate(raw)
        if review.fingerprint in entries:
            raise ValueError("Duplicate review fingerprint")
        entries[review.fingerprint] = review
    return entries


def _approved_candidates(candidates, approvals, holdout_groups, holdout_hashes, counts):
    registry = DocumentRegistry()
    for raw in read_rows([candidates]):
        counts["candidate_rows"] += 1
        try:
            document = KnowledgeDocument.model_validate((raw or {})["document"])
            fingerprint = document.fingerprint()
            if raw["fingerprint"] != fingerprint:
                raise ValueError("Candidate fingerprint mismatch")
        except (ValueError, KeyError, TypeError):
            counts["invalid_candidates"] += 1
            continue
        if (
            document.split not in {"train", "knowledge"}
            or _group_keys(document.model_dump()) & holdout_groups
            or document.content_sha256 in holdout_hashes
        ):
            counts["excluded_heldout"] += 1
            continue
        review = approvals.get(fingerprint)
        if not approved(document, review):
            counts["not_approved"] += 1
            continue
        if not registry.register(document, fingerprint):
            counts["duplicates"] += 1
            continue
        yield document, review, fingerprint


def build_index(candidates, approvals, output, *, replace=False, heldout_cases=()):
    """Publish an immutable, versioned index only from explicitly approved candidates."""
    approvals = load_approvals(approvals)
    holdout_groups, holdout_hashes = _holdouts([candidates], heldout_cases)
    counts = Counter()
    fingerprints = []
    with (
        atomic_output(output, replace=replace) as temporary,
        closing(sqlite3.connect(temporary)) as db,
        db,
    ):
        db.execute("PRAGMA foreign_keys=ON")
        initialize(db)
        for document, review, fingerprint in _approved_candidates(
            candidates, approvals, holdout_groups, holdout_hashes, counts
        ):
            counts["chunks"] += insert_document(db, document, review)
            counts["approved_documents"] += 1
            fingerprints.append(fingerprint + ":" + sha256(review.license_notice))
        if not counts["approved_documents"] or not counts["chunks"]:
            raise ValueError("No approved documents; no index was published")
        index_version = sha256("\n".join(sorted(fingerprints)))
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "index_version": index_version,
            "documents": str(counts["approved_documents"]),
            "chunks": str(counts["chunks"]),
            "created_at": datetime.now(UTC).isoformat(),
        }
        db.executemany("INSERT INTO manifest VALUES (?, ?)", manifest.items())
        db.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('integrity-check')")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Index integrity check failed")
        # Publish only after the database is fully closed and committed.
    return {**counts, "index_version": index_version}


def evaluate(index, queries, *, top_k=4):
    """Document recall/MRR on explicit held-out retrieval queries; not model evaluation."""
    hits = recall = mrr = elapsed = 0.0
    count = 0
    version = None
    for raw in read_rows([queries]):
        if not raw or not isinstance(raw.get("query"), str) or has_secret(raw["query"]):
            raise ValueError("Invalid retrieval evaluation query")
        expected = raw.get("expected_document_ids")
        if (
            not isinstance(expected, list)
            or not expected
            or not all(isinstance(x, str) for x in expected)
        ):
            raise ValueError("Evaluation query requires expected document IDs")
        start = perf_counter()
        rows, version = search(index, raw["query"], top_k)
        elapsed += perf_counter() - start
        ranked = list(dict.fromkeys(row["document_id"] for row in rows))
        relevant = set(expected)
        found = set(ranked) & relevant
        hits += bool(found)
        recall += len(found) / len(relevant)
        mrr += next(
            (1 / (i + 1) for i, name in enumerate(ranked) if name in relevant), 0
        )
        count += 1
    if not count:
        raise ValueError("Retrieval evaluation requires queries")
    return {
        "queries": count,
        "top_k": top_k,
        "hit_rate": hits / count,
        "mean_document_recall": recall / count,
        "mean_reciprocal_rank": mrr / count,
        "mean_query_ms": round(elapsed * 1000 / count, 2),
        "index_version": version,
        "scope": "retrieval_only_not_model_or_runtime_validation",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--input", action="append", required=True)
    prepare.add_argument("--heldout-cases", action="append", default=[])
    build = sub.add_parser("build")
    build.add_argument("--candidates", required=True)
    build.add_argument("--approvals", required=True)
    build.add_argument("--heldout-cases", action="append", default=[])
    evaluation = sub.add_parser("evaluate")
    evaluation.add_argument("--index", required=True)
    evaluation.add_argument("--queries", required=True)
    evaluation.add_argument("--top-k", type=int, choices=range(1, 7), default=4)
    for command in (prepare, build, evaluation):
        command.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    # Output destinations are fixed by the command, never selected by an argument.
    if args.action == "prepare":
        report = validated_output_path("prepare.report.json")
        result = prepare_documents(
            args.input,
            "knowledge.review.jsonl",
            replace=args.replace,
            heldout_cases=args.heldout_cases,
        )
    elif args.action == "build":
        report = validated_output_path("build.report.json")
        result = build_index(
            args.candidates,
            args.approvals,
            "knowledge.sqlite",
            replace=args.replace,
            heldout_cases=args.heldout_cases,
        )
    else:
        report = validated_output_path("retrieval-eval.report.json")
        result = evaluate(args.index, args.queries, top_k=args.top_k)
    write_report(report, result, replace=args.replace)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
