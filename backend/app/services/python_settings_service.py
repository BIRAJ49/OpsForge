"""The variables that a Python app reads through a settings library.

These are pydantic-settings, python-decouple, Starlette, django-environ and environs. The
code is only searched, never run.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

BASE_SETTINGS = "BaseSettings"
LONGEST_STATEMENT = 800
LONGEST_CALL = 300

LONG_TEXT = re.compile(r'"""[\s\S]*?"""|' + r"'''[\s\S]*?'''")
CLASS_LINE = re.compile(
    r"^([ \t]*)class[ \t]{1,9}(\w{1,80})[ \t]{0,9}(?:\(([^()\n]{0,300})\))?[ \t]{0,9}:"
)
FIELD = re.compile(r"([A-Za-z]\w{0,80})[ \t]{0,9}:([\s\S]*)")
PREFIX = re.compile(r"\benv_prefix\s{0,9}=\s{0,9}[\"'](\w{0,40})[\"']")
CASE_SENSITIVE = re.compile(r"\bcase_sensitive\s{0,9}=\s{0,9}True\b")
ALIAS = re.compile(
    r"\b(?:validation_alias|alias|env)\s{0,9}=\s{0,9}(?:AliasChoices\(\s{0,40})?[\"'](\w{1,80})[\"']"
)
DEFAULT = re.compile(r"\bdefault(?:_factory)?\s{0,9}=\s{0,9}(?!\.\.\.)")
# An argument with a name, or none at all, is not a default value.
NO_DEFAULT = re.compile(r"\.\.\.|\w{1,40}\s{0,9}=|\)|$")
SECRET = re.compile(r"(?:SECRET|KEY|TOKEN|PASSWORD|PASS)$", re.IGNORECASE)

VARIABLE = r"[\"']([A-Z][A-Z0-9_]{0,80})[\"']"
CONFIG_CALL = re.compile(rf"\bconfig(?:\.(\w{{1,20}}))?\(\s{{0,40}}{VARIABLE}")
ENV_CALL = re.compile(rf"\benv(?:\.(\w{{1,20}}))?\(\s{{0,40}}{VARIABLE}")
# The calls of these libraries look like ordinary functions, so their import has to be there.
CALLS = (
    (re.compile(r"\bdecouple\b|\bstarlette\.config\b"), CONFIG_CALL),
    (re.compile(r"\benviron\.(?:Env|FileAwareEnv)\(|\benvirons\b"), ENV_CALL),
)
DATABASE_CALL = re.compile(r"\benv\.(?:db|db_url|dj_db_url)\(\s{0,40}\)")
DECLARED = re.compile(
    r"\b([A-Z][A-Z0-9_]{0,80})\s{0,9}=\s{0,9}\(\s{0,9}\w{1,40}\s{0,9},"
)


@dataclass
class _Class:
    name: str
    bases: list[str]
    statements: list[str] = field(default_factory=list)

    def setting(self, pattern: re.Pattern) -> re.Match | None:
        """A value of `model_config`, or of the class `Config` from before."""
        for statement in self.statements:
            if statement.startswith(("model_config", "class Config")):
                return pattern.search(statement)
        return None


def settings_variables(texts: Iterable[str]) -> dict[str, bool]:
    """The variables by name, and whether the app needs somebody to set them.

    One with a default only counts as needed when it looks like a key or a password,
    because a placeholder would take the place of a number or a switch that works.
    """
    texts = [LONG_TEXT.sub("''", text) for text in texts]
    variables: dict[str, bool] = {}
    for name, needed in [*_called(texts), *_declared_in_classes(texts)]:
        variables[name] = variables.get(name, False) or needed
    return variables


def _is_needed(name: str, *, has_default: bool, is_text: bool) -> bool:
    return not has_default or (is_text and SECRET.search(name) is not None)


# --- Calls -----------------------------------------------------------------


def _called(texts: list[str]) -> Iterable[tuple[str, bool]]:
    for library, call in CALLS:
        if not any(library.search(text) for text in texts):
            continue
        defaults = {name for text in texts for name in DECLARED.findall(text)}
        for text in texts:
            for match in call.finditer(text):
                kind, name = match.groups()
                given = _until_closed(text, match.end())
                yield (
                    name,
                    _is_needed(
                        name,
                        has_default=name in defaults or _gives_default(given),
                        is_text=kind in {None, "str"} and "cast" not in given,
                    ),
                )
            if call is ENV_CALL and DATABASE_CALL.search(text):
                yield "DATABASE_URL", True


def _gives_default(arguments: str) -> bool:
    second = arguments.lstrip(" \t\r\n,")
    return bool(DEFAULT.search(arguments)) or NO_DEFAULT.match(second) is None


def _until_closed(text: str, start: int) -> str:
    """The rest of a call, up to the bracket that closes it."""
    depth = 0
    part = text[start : start + LONGEST_CALL]
    for index, character in enumerate(part):
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
            if depth < 0:
                return part[:index]
    return part


# --- Classes ---------------------------------------------------------------


def _declared_in_classes(texts: list[str]) -> Iterable[tuple[str, bool]]:
    if not any(BASE_SETTINGS in text for text in texts):
        return
    classes = [item for text in texts for item in _classes(text)]
    # A field with one of these types is a group of settings and no variable itself.
    groups = {item.name for item in classes if not any("Enum" in b for b in item.bases)}
    groups.add("ClassVar")
    for item, prefix, exact in _settings_classes(classes):
        for statement in item.statements:
            found = _variable(statement, prefix, groups)
            if found:
                name, needed = found
                yield (name if exact else name.upper()), needed


def _settings_classes(classes: list[_Class]) -> Iterable[tuple[_Class, str, bool]]:
    """The classes that read variables, with their prefix and whether case matters."""
    children = defaultdict(list)
    for item in classes:
        for base in item.bases:
            children[base].append(item)
    waiting = [(item, "", False) for item in children[BASE_SETTINGS]]
    seen = set()
    while waiting:
        item, prefix, exact = waiting.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        own = item.setting(PREFIX)
        prefix = own[1] if own else prefix
        exact = exact or item.setting(CASE_SENSITIVE) is not None
        # Once for each name: a file can have thousands of classes with the same one.
        below = children.pop(item.name, [])
        waiting += [(child, prefix, exact) for child in below]
        yield item, prefix, exact


@dataclass
class _Open:
    """A class around the current line, with its indent and the one of its content."""

    item: _Class
    indent: int
    inner: int | None = None


def _classes(text: str) -> list[_Class]:
    """Every class with the statements directly inside it."""
    found: list[_Class] = []
    around: list[_Open] = []
    for line in text.splitlines():
        content = line.strip()
        if not content or content.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        closes = content[0] in ")]}"
        while around and indent <= around[-1].indent and not closes:
            around.pop()
        if around:
            current = around[-1]
            current.inner = indent if current.inner is None else current.inner
            is_new = indent == current.inner and not closes
            _add_line(current.item, content, is_new=is_new)
        item = _opened_class(line)
        if item:
            found.append(item)
            around.append(_Open(item, indent))
    return found


def _opened_class(line: str) -> _Class | None:
    opened = CLASS_LINE.match(line)
    if opened is None or opened[2] == "Config":
        return None
    bases = (opened[3] or "").split(",")
    return _Class(opened[2], [base.strip().rpartition(".")[2] for base in bases])


def _add_line(item: _Class, line: str, *, is_new: bool) -> None:
    if is_new or not item.statements:
        item.statements.append(line[:LONGEST_STATEMENT])
    elif len(item.statements[-1]) < LONGEST_STATEMENT:
        item.statements[-1] += f"\n{line[:LONGEST_STATEMENT]}"


def _variable(statement: str, prefix: str, groups: set[str]) -> tuple[str, bool] | None:
    match = FIELD.fullmatch(statement)
    if match is None:
        return None
    annotation, value = _split_value(match[2])
    words = set(re.findall(r"\w+", annotation))
    if not words or words & groups:
        return None
    alias = ALIAS.search(f"{annotation}={value}")
    name = alias[1] if alias else f"{prefix}{match[1]}"
    needed = _is_needed(
        name, has_default=_has_default(value), is_text="str" in annotation.lower()
    )
    return name, needed


def _split_value(text: str) -> tuple[str, str]:
    """The type of a field and its value, without comments."""
    depth, quote, clean = 0, "", []
    split = None
    skipping = False
    for character in text:
        if skipping:
            skipping = character != "\n"
            continue
        if quote:
            quote = "" if character == quote else quote
        elif character in "\"'":
            quote = character
        elif character == "#":
            skipping = True
            continue
        elif character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif character == "=" and depth == 0 and split is None:
            split = len(clean)
        clean.append(character)
    whole = "".join(clean)
    return (whole, "") if split is None else (whole[:split], whole[split + 1 :])


def _has_default(value: str) -> bool:
    value = value.strip()
    if not value:
        return False
    details = re.match(r"(?:\w{1,40}\.)?Field\(\s{0,200}", value)
    if details is None:
        return value != "..."
    inside = value[details.end() :]
    return bool(DEFAULT.search(inside)) or NO_DEFAULT.match(inside) is None
