"""Versioned immutable SQLite FTS5 knowledge index, no embedding service needed."""

import math
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from app.services.chatbot.knowledge.contracts import (
    LICENSES,
    has_secret,
    sha256,
    validate_uri,
)

SCHEMA_VERSION = "1"
CHUNK_CHARS = 1700
CHUNK_OVERLAP = 180
MAX_RESULTS = 6
STOPWORDS = {
    "why",
    "what",
    "when",
    "where",
    "how",
    "which",
    "the",
    "and",
    "for",
    "from",
    "can",
    "could",
    "would",
    "should",
    "my",
    "is",
    "are",
    "this",
    "that",
    "with",
    "please",
    "help",
    "explain",
    "about",
    "have",
    "has",
    "does",
    "did",
    "not",
    "then",
    "more",
    "into",
    "your",
    "our",
    "me",
    "it",
    "to",
    "of",
    "in",
    "a",
}


def chunks(content):
    """Deterministic newline-aware chunks with bounded overlap."""
    start = 0
    while start < len(content):
        end = min(start + CHUNK_CHARS, len(content))
        if end < len(content):
            boundary = content.rfind("\n", start + CHUNK_CHARS // 2, end)
            if boundary > start:
                end = boundary + 1
        value = content[start:end].strip()
        if value:
            yield start, end, value
        if end >= len(content):
            break
        next_start = max(start + 1, end - CHUNK_OVERLAP)
        line = content.find("\n", next_start, end)
        start = line + 1 if line >= 0 and line + 1 < end else next_start


def initialize(db):
    db.executescript("""
      CREATE TABLE manifest (key TEXT PRIMARY KEY, value TEXT NOT NULL);
      CREATE TABLE notices (hash TEXT PRIMARY KEY, notice TEXT NOT NULL);
      CREATE TABLE documents (
        document_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        domain TEXT NOT NULL,
        kind TEXT NOT NULL,
        validation TEXT NOT NULL,
        validation_reference TEXT,
        source_uri TEXT NOT NULL,
        source_revision TEXT NOT NULL,
        license_spdx TEXT NOT NULL,
        content_sha256 TEXT NOT NULL UNIQUE,
        approval_fingerprint TEXT NOT NULL,
        notice_hash TEXT NOT NULL REFERENCES notices(hash),
        lineage_group TEXT NOT NULL
      );
      CREATE TABLE chunks (
        chunk_id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(document_id),
        ordinal INTEGER NOT NULL,
        start_char INTEGER NOT NULL,
        end_char INTEGER NOT NULL,
        content TEXT NOT NULL,
        content_sha256 TEXT NOT NULL
      );
      CREATE VIRTUAL TABLE chunks_fts USING fts5(
        chunk_id UNINDEXED, title, domain, content, tokenize='porter unicode61'
      );
    """)


def insert_document(db, document, approval):
    notice_hash = sha256(approval.license_notice)
    db.execute(
        "INSERT OR IGNORE INTO notices VALUES (?, ?)",
        (notice_hash, approval.license_notice),
    )
    db.execute(
        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            document.document_id,
            document.title,
            document.domain,
            document.kind,
            document.validation,
            document.validation_reference,
            document.source_uri,
            document.source_revision,
            document.license_spdx,
            document.content_sha256,
            document.fingerprint(),
            notice_hash,
            document.lineage_group,
        ),
    )
    count = 0
    for ordinal, (start, end, value) in enumerate(chunks(document.content)):
        digest = sha256(value)
        chunk_id = "kb-" + sha256(f"{document.document_id}:{ordinal}:{digest}")[:32]
        db.execute(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
            (chunk_id, document.document_id, ordinal, start, end, value, digest),
        )
        db.execute(
            "INSERT INTO chunks_fts VALUES (?, ?, ?, ?)",
            (chunk_id, document.title, document.domain, value),
        )
        count += 1
    return count


def query_expression(question):
    terms = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]{1,63}", question.lower()):
        if token in STOPWORDS or token in terms or token.isdigit():
            continue
        terms.append(token)
        if len(terms) >= 12:
            break
    return " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)


@contextmanager
def _opened(path: str | Path):
    """The read-only index and its version, with a limit on the time of a search."""
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Knowledge index is not a file")
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1.0)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        deadline = monotonic() + 1.5
        db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        manifest = dict(db.execute("SELECT key, value FROM manifest"))
        if manifest.get("schema_version") != SCHEMA_VERSION or not manifest.get(
            "index_version"
        ):
            raise ValueError("Unsupported knowledge index")
        yield db, manifest["index_version"]


def search(path: str | Path, question: str, top_k=4):
    """Retrieve only bounded approved evidence from a read-only operator-mounted index."""
    expression = query_expression(question)
    top_k = max(1, min(int(top_k), MAX_RESULTS))
    with _opened(path) as (db, version):
        if not expression:
            return [], version
        matches = db.execute(
            """
            SELECT c.chunk_id, c.content, c.content_sha256 AS chunk_hash, c.ordinal,
                   d.document_id,d.title,d.domain,d.kind,d.validation,d.validation_reference,
                   d.source_uri,d.source_revision,d.license_spdx,d.content_sha256 AS document_hash,
                   d.notice_hash, bm25(chunks_fts, 0.0, 3.0, 2.0, 1.0) AS score
              FROM chunks_fts
              JOIN chunks c ON c.chunk_id=chunks_fts.chunk_id
              JOIN documents d ON d.document_id=c.document_id
             WHERE chunks_fts MATCH ?
             ORDER BY score ASC, c.chunk_id ASC LIMIT ?
        """,
            (expression, top_k * 6),
        ).fetchall()
    return _select_matches(matches, top_k), version


def find_document(path: str | Path, document_id: str):
    """One approved document that is short enough to be stored in one piece."""
    with _opened(path) as (db, version):
        rows = db.execute(
            """
            SELECT c.chunk_id, c.content, c.content_sha256 AS chunk_hash, c.ordinal,
                   d.document_id,d.title,d.domain,d.kind,d.validation,d.validation_reference,
                   d.source_uri,d.source_revision,d.license_spdx,d.content_sha256 AS document_hash,
                   d.notice_hash, 0.0 AS score
              FROM documents d
              JOIN chunks c ON c.document_id=d.document_id
             WHERE d.document_id = ? LIMIT 2
        """,
            (document_id,),
        ).fetchall()
    return (_select_matches(rows, 1) if len(rows) == 1 else []), version


def _validate_match(row):
    if (
        len(row["content"]) > CHUNK_CHARS
        or sha256(row["content"]) != row["chunk_hash"]
        or not math.isfinite(row["score"])
        or row["license_spdx"] not in LICENSES
        or has_secret(row["content"])
        or has_secret(row["title"])
    ):
        raise ValueError("Knowledge chunk integrity or safety failure")
    validate_uri(row["source_uri"])
    if row["validation_reference"]:
        validate_uri(row["validation_reference"])


def _select_matches(matches, top_k):
    counts = {}
    selected = []
    for row in matches:
        if counts.get(row["document_id"], 0) >= 2:
            continue
        _validate_match(row)
        counts[row["document_id"]] = counts.get(row["document_id"], 0) + 1
        selected.append(dict(row))
        if len(selected) >= top_k:
            break
    return selected


def knowledge_evidence(matches, index_version):
    """Persist references only; retrieved text exists only in model context."""
    evidence, context = [], []
    for row in matches:
        metadata = {
            "id": row["chunk_id"],
            "source_type": "knowledge",
            "resource_id": row["document_id"],
            "name": row["title"],
            "origin": "approved_knowledge",
            "status": "ok",
            "kind": row["kind"],
            "validation": row["validation"],
            "source_uri": row["source_uri"],
            "source_revision": row["source_revision"],
            "license_spdx": row["license_spdx"],
            "license_notice_sha256": row["notice_hash"],
            "document_sha256": row["document_hash"],
            "chunk_sha256": row["chunk_hash"],
            "index_version": index_version,
            "observed_at": datetime.now(UTC).isoformat(),
        }
        if row["validation_reference"]:
            metadata["validation_reference"] = row["validation_reference"]
        evidence.append(metadata)
        context.append({**metadata, "content": row["content"]})
    return evidence, context
