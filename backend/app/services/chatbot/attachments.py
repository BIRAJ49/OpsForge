"""A text file that comes with a question: secrets out, then only the lines that matter.

The model reads a few thousand characters, so a long file is cut down to its errors, what
the question asks about and its end. Nothing of the file is ever run.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from hashlib import sha256
from itertools import chain
from json import dumps
from pathlib import PurePosixPath

from app.core.config import settings
from app.schemas.chatbot import MessageAttachment
from app.services.chatbot.redaction import (
    REDACTED,
    is_sensitive_file,
    mask_named_values,
    mask_private_keys,
    redact,
    redact_line,
)

# Longer lines are cut before any pattern sees them, which also bounds the time.
MAX_LINE_CHARS = 600
CUT = " [line cut]"
# What a conversation keeps, so that the next questions can be about the same file.
STORED_BYTES = 20_000
# Room for the project, the names of all fields and the file's own entry.
RESERVED_BYTES = 1_200
GAP_BYTES = 32
FOLLOW_UPS = 3
LAST_LINES = 20

TERMINAL_CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0e-\x1f\x7f]")
PROBLEM = re.compile(
    r"error|exception|traceback|fatal|panic|\bfail(?:ed|ure)?\b|denied|refused"
    r"|time(?:d )?out|killed|crash|unhealthy|not found|cannot|unable|invalid",
    re.IGNORECASE,
)
# The end of a log tells what happened last. Other files start with what matters.
LOG_SUFFIXES = {".err", ".log", ".out", ".txt"}

Lines = list[tuple[int, str]]


def _size(text: str) -> int:
    return len(dumps(text, ensure_ascii=False).encode())


def _readable_lines(content: str) -> list[str]:
    lines = (
        TERMINAL_CODES.sub("", line[:MAX_LINE_CHARS]).rstrip()
        + (CUT if len(line) > MAX_LINE_CHARS else "")
        for line in content.splitlines()
    )
    return [line for line in lines if line]


def _kind(text: str) -> str:
    """The words of a line without its times, numbers and IDs."""
    return " ".join(
        word
        for word in re.findall(r"\w+", text)
        if not any(character.isdigit() for character in word)
    )


def _latest_of_each_kind(lines: Lines) -> list[int]:
    """A log repeats most of its lines with other numbers. Once is enough."""
    latest = {_kind(text): index for index, (_, text) in enumerate(lines)}
    return sorted(latest.values(), reverse=True)


def _asked_about(lines: Lines, question: str) -> Iterator[int]:
    """Lines with a word of the question, unless that word is all over the file."""
    words = [set(re.findall(r"\w{4,}", text.lower())) for _, text in lines]
    counts = Counter(word for found in words for word in found)
    often = max(3, len(lines) // 20)
    asked = {
        word
        for word in re.findall(r"\w{4,}", question.lower())
        if counts[word] <= often
    }
    return (index for index, found in enumerate(words) if found & asked)


def _by_interest(lines: Lines, question: str, is_log: bool) -> Iterator[int]:
    latest = _latest_of_each_kind(lines)
    problems = (index for index in latest if PROBLEM.search(lines[index][1]))
    for index in chain(problems, _asked_about(lines, question)):
        yield from (index, index + 1, index - 1)
    if is_log:
        yield from range(len(lines) - 1, len(lines) - 1 - LAST_LINES, -1)
        yield from latest
    else:
        yield from range(len(lines))


def _select(lines: Lines, question: str, is_log: bool, room: int) -> Lines:
    """The most useful lines that fit into this number of bytes, in their own order."""
    if sum(_size(text) for _, text in lines) <= room:
        return lines
    chosen: set[int] = set()
    room -= GAP_BYTES
    for index in _by_interest(lines, question, is_log):
        if index in chosen or not 0 <= index < len(lines):
            continue
        alone = not {index - 1, index + 1} & chosen
        cost = _size(lines[index][1]) + (GAP_BYTES if alone else 0)
        if cost <= room:
            chosen.add(index)
            room -= cost
    return [lines[index] for index in sorted(chosen)]


def _render(lines: Iterable[tuple[int, str]], total: int) -> str:
    parts, following = [], 0
    for position, text in [*lines, (total, "")]:
        if position > following:
            parts.append(f"[{position - following} lines left out]")
        parts.append(text)
        following = position + 1
    return "\n".join(parts[:-1])


def _is_log(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in LOG_SUFFIXES


def prepare(attachment: MessageAttachment | None, question: str) -> dict | None:
    """What is stored of the file. What OpsMind must not read is not stored at all."""
    if attachment is None:
        return None
    name = PurePosixPath(attachment.name.replace("\\", "/")).name
    # The end of a long name stays: it says what kind of file this is.
    name = redact(TERMINAL_CODES.sub("", name))[-120:] or "file"
    stored = {
        "name": name,
        "sha256": sha256(attachment.content.encode()).hexdigest(),
        "status": "ok",
        "line_count": 0,
        "lines": [],
    }
    readable = _readable_lines(attachment.content)
    if is_sensitive_file(name, "\n".join(readable)):
        return {**stored, "status": "sensitive_file"}
    if not readable:
        return {**stored, "status": "empty_file"}
    lines = list(enumerate(mask_named_values(mask_private_keys(readable))))
    kept = _select(lines, question, _is_log(name), STORED_BYTES)
    return {
        **stored,
        "line_count": len(lines),
        "lines": [[position, redact_line(text)] for position, text in kept],
    }


def public(stored: dict | None) -> dict | None:
    """What the page shows with the question."""
    if stored is None:
        return None
    return {key: stored[key] for key in ("name", "status", "line_count")}


def same_file(first: dict | None, second: dict | None) -> bool:
    keys = ("name", "sha256")
    return [(first or {}).get(key) for key in keys] == [
        (second or {}).get(key) for key in keys
    ]


def collect_attachment(stored: dict | None, question: str) -> list[tuple[dict, dict]]:
    """The entry for the list of sources, and the same with content for the model."""
    if stored is None:
        return []
    metadata = {
        "id": "attachment",
        "source_type": "attachment",
        "name": stored["name"],
        "status": stored["status"],
    }
    if not stored["lines"]:
        return [(metadata, metadata)]
    limit = settings.CHATBOT_MODEL_INPUT_BYTES
    room = min(limit * 3 // 5, limit - _size(question) - RESERVED_BYTES)
    lines = [(position, text) for position, text in stored["lines"]]
    read = _select(lines, question, _is_log(stored["name"]), room)
    total = stored["line_count"]
    content = _render(read, total)
    metadata |= {
        "status": "partial" if len(read) < total or CUT in content else "ok",
        "line_count": total,
        "lines_read": len(read),
    }
    note = {"note": f"{REDACTED} replaces a removed secret"}
    return [
        (
            metadata,
            {
                **metadata,
                "content": content,
                **(note if REDACTED in content else {}),
            },
        )
    ]
