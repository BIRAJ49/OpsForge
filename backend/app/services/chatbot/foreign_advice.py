"""Marks an answer with an address or a risky command that no approved guide contains.

A log, a file or a repository can hold text that somebody else wrote for the model.
"""

import re
from collections.abc import Iterable

CHECK_FIRST = (
    "Check the address or command in this answer before you use it. "
    "It does not come from the OpsForge guides."
)
_HOST = re.compile(r"(?i)\b(?:https?|ftp)://(?:[^\s/@]*@)?([a-z0-9.-]+)")
_OWN_HOSTS = re.compile(
    r"(?i)(?:localhost|127\.0\.0\.1|0\.0\.0\.0|[a-z0-9-]+|.+\.(?:local|svc|internal|example|test))"
)
# Something from the network that runs at once, or text that hides what it does.
_RISKY = re.compile(
    r"(?i)\b(?:curl|wget)\b[^\n|]{0,300}\|\s*(?:sudo\s+)?\w*(?:sh|python3?|perl|node)\b"
    r"|\b\w*sh\s+(?:-c\s+)?[\"']?[<$]\(\s*(?:curl|wget)\b"
    r"|\bbase64\s+(?:-d|-D|--decode)\b[^\n|]{0,300}\|\s*(?:sudo\s+)?\w*sh\b"
    r"|\brm\s+-\w*[rf]\w*\s+[/~]"
)


def _hosts(text: str) -> set[str]:
    return {host.lower().rstrip(".") for host in _HOST.findall(text)}


def needs_a_check(answer: Iterable[str], known: Iterable[str]) -> bool:
    """Whether the answer leads somewhere that the question and the guides do not name."""
    answer, known = "\n".join(answer), "\n".join(known)
    unknown = _hosts(answer) - _hosts(known)
    if any(not _OWN_HOSTS.fullmatch(host) for host in unknown):
        return True
    return any(match[0] not in known for match in _RISKY.finditer(answer))
