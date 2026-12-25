#!/usr/bin/env bash
# Executed in a checkout of the GitOps main branch. It only prepares the
# canonical production overlay and refuses edits beyond the exact digest pair.
set -euo pipefail
backend=${1:?backend digest required}
frontend=${2:?frontend digest required}
[[ "$backend" =~ ^sha256:[0-9a-f]{64}$ && "$frontend" =~ ^sha256:[0-9a-f]{64}$ ]] || exit 1
path=applications/opsforge/overlays/production/kustomization.yaml
[[ -f "$path" && ! -L "$path" && "$(realpath "$path")" == "$(pwd -P)/$path" ]] || exit 1
[[ -z "$(git status --porcelain=v1 --untracked-files=all)" ]] || exit 1

python3 scripts/update-images.py --environment production \
  --backend "ghcr.io/biraj49/opsforge-backend@$backend" \
  --frontend "ghcr.io/biraj49/opsforge-frontend@$frontend"

export OVERLAY_PATH="$path" BACKEND_DIGEST="$backend" FRONTEND_DIGEST="$frontend"
python3 - <<'PY'
import os
import re
import subprocess
from pathlib import Path

path = os.environ["OVERLAY_PATH"]
base = subprocess.check_output(["git", "show", f"HEAD:{path}"], text=True)
current = Path(path).read_text(encoding="utf-8")
pattern = re.compile(r"(?m)^(\s*digest:\s*)sha256:[0-9a-f]{64}(\s*)$")


def normalized(document):
    text, count = pattern.subn(r"\1sha256:<digest>\2", document)
    if count != 2:
        raise SystemExit("expected exactly two digest selections")
    return text


if normalized(base) != normalized(current):
    raise SystemExit("production promotion changed more than the image digests")
for component in ("backend", "frontend"):
    expected = os.environ[f"{component.upper()}_DIGEST"]
    block = re.search(
        rf"(?ms)^\s*-\s+name:\s*ghcr\.io/biraj49/opsforge-{component}\s*$"
        r"(?P<body>.*?)(?=^\s*-\s+name:|\Z)", current
    )
    if not block or not re.search(rf"(?m)^\s*digest:\s*{expected}\s*$", block["body"]):
        raise SystemExit(f"expected exact {component} digest")
PY

changed=$({ git diff --name-only; git ls-files --others --exclude-standard; } | sort -u)
[[ -z "$changed" || "$changed" == "$path" ]] || exit 1
git diff --check
