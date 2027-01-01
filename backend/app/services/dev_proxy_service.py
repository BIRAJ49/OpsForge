"""The requests that the development server of a page sends on to the backend.

The built page has no such server, so its image has to do the same. Otherwise the page
opens, but gets no data.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from app.services.frontend_api_service import is_local
from app.services.source_files import safe_read_text

JSON_FILES = ("proxy.conf.json", "src/proxy.conf.json")
CODE_FILES = (
    "vite.config.js",
    "vite.config.ts",
    "vite.config.mjs",
    "vite.config.mts",
    "vue.config.js",
    "package.json",
)
CONFIG_LIMIT = 30_000
SETTING = re.compile(r"\bproxy['\"]?\s{0,9}:\s{0,9}(?=[{'\"])")
TOKEN = re.compile(
    r"""(?P<text>(?P<quote>['"`]).{0,300}?(?P=quote))"""
    r"""|(?P<comment>//.*|/\*[\s\S]{0,2000}?\*/)"""
    r"""|(?P<mark>[{}:])"""
)
# The fixed start of a path. In an expression, a dot stands for any letter.
PLAIN_START = re.compile(r"/[\w./~-]*", re.ASCII)
EXPRESSION_START = re.compile(r"\^(/[\w/~-]*)", re.ASCII)
PATH = re.compile(r"(?:/[\w.~-]+)+/?", re.ASCII)
NEW_START = re.compile(r"(?:/[\w.~-]+)*/?", re.ASCII)
TARGET = re.compile(r"""['"`](?:http|ws)s?:(//[^/\s'"`]{1,200})(/[\w./~-]*)?""")
REWRITE = re.compile(r"\b(?:rewrite|pathRewrite)\b")
REWRITTEN = re.compile(
    r"""(?:replace\([^,\n]{1,120},|\{\s{0,99}['"]\^?/[^'"\n]{0,80}['"]\s{0,9}:)"""
    r"""\s{0,9}(['"])([^'"\n]{0,80})\1"""
)
SOCKETS = re.compile(r"""\bws['"]?\s{0,9}:\s{0,9}true""")
# A request for data that is neither a file nor a page, as Create React App sees it.
REST = "client_max_body_size 0; try_files $uri $uri/ @backend;"


def find_proxy(directory: Path) -> dict:
    """The paths for the backend, and how each of them starts there."""
    for name in JSON_FILES:
        text = _text(directory / name)
        if text:
            return _read(text)
    for name in CODE_FILES:
        text = _text(directory / name)
        setting = SETTING.search(text)
        if setting:
            return _read(text[setting.end() :])
    return {}


def _text(path: Path) -> str:
    """The settings without their comments, which can hold an old proxy."""
    text = safe_read_text(path, CONFIG_LIMIT) if path.is_file() else ""
    return TOKEN.sub(lambda token: "" if token["comment"] else token[0], text)


def _read(text: str) -> dict:
    text = text.lstrip()
    if not text.startswith("{"):
        target = TARGET.match(text)
        rest = target and is_local(target[1]) and target[2] in (None, "/")
        return {"proxy_rest": True} if rest else {}
    paths, sockets = {}, []
    for key, options in _entries(text):
        path = _fixed_start(key)
        target = TARGET.search(options)
        if path is None or target and not is_local(target[1]):
            continue
        paths[path] = _start_at_backend(path, options, target)
        if SOCKETS.search(options):
            sockets.append(path)
    found = {"proxy_paths": paths, "proxy_sockets": sockets}
    return {name: value for name, value in found.items() if value}


def _entries(text: str) -> Iterator[tuple[str, str]]:
    """Each path of `{ '/api': { … }, '/auth': '…' }` with what belongs to it."""
    depth = start = 0
    key = last = None
    for token in TOKEN.finditer(text):
        mark = token["mark"]
        if mark == ":" and depth == 1 and last is not None and last["text"]:
            if key is not None:
                yield key, text[start : last.start()]
            key, start = last["text"][1:-1], token.end()
        depth += {"{": 1, "}": -1}.get(mark, 0)
        if depth == 0:
            break
        last = token
    if key is not None:
        yield key, text[start:]


def _fixed_start(key: str) -> str | None:
    start = EXPRESSION_START.match(key) or PLAIN_START.match(key)
    path = start[start.lastindex or 0] if start else ""
    return path if PATH.fullmatch(path) else None


def _start_at_backend(path: str, options: str, target: re.Match | None) -> str:
    if REWRITE.search(options):
        rewritten = REWRITTEN.search(options)
        path = rewritten[2] if rewritten else ""
    return ((target and target[2]) or "").rstrip("/") + path


def has_proxy(profile: dict) -> bool:
    return bool(profile.get("proxy_rest") or _paths(profile))


def _paths(profile: dict) -> dict[str, str]:
    """Only what can stand in the settings of nginx, as people can change a setup."""
    paths = profile.get("proxy_paths")
    return {
        path: start
        for path, start in (paths.items() if isinstance(paths, dict) else ())
        if PATH.fullmatch(path) and NEW_START.fullmatch(str(start))
    }


def nginx_locations(profile: dict, server: str) -> list[str]:
    """The same rules for nginx, with the backend at `server`."""
    sockets = profile.get("proxy_sockets") or []
    # A page can send files of any size to its backend.
    common = "proxy_set_header Host $http_host; client_max_body_size 0;"
    rules = []
    for path, start in _paths(profile).items():
        rule = f"proxy_pass http://{server}; {common}"
        if path in sockets:
            rule += " proxy_http_version 1.1; proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade;"
        if start != path:
            new = f"{start.rstrip('/')}/$1"
            rule = f"rewrite ^{path.rstrip('/')}/?(.*)$ {new} break; {rule}"
        rules.append(f"location {path} {{ {rule} }}")
    if profile.get("proxy_rest"):
        rules.append(
            f'location @backend {{ if ($http_accept !~ "text/html") {{ proxy_pass http://{server}; break; }} '
            f"rewrite ^ /index.html last; {common} }}"
        )
    return rules
