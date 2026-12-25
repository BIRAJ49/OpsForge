#!/usr/bin/env bash
set -euo pipefail

policy="$(git rev-parse --show-toplevel)/.github/scripts/prepare-production-gitops.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q
mkdir -p applications/opsforge/overlays/production scripts
path=applications/opsforge/overlays/production/kustomization.yaml
old_backend="sha256:$(printf 'a%.0s' {1..64})"
old_frontend="sha256:$(printf 'b%.0s' {1..64})"
new_backend="sha256:$(printf 'c%.0s' {1..64})"
new_frontend="sha256:$(printf 'd%.0s' {1..64})"
cat > "$path" <<YAML
images:
  - name: ghcr.io/biraj49/opsforge-backend
    newName: ghcr.io/biraj49/opsforge-backend
    digest: $old_backend
  - name: ghcr.io/biraj49/opsforge-frontend
    newName: ghcr.io/biraj49/opsforge-frontend
    digest: $old_frontend
YAML
cat > scripts/update-images.py <<'PY'
import os
import re
import sys
from pathlib import Path

path = Path("applications/opsforge/overlays/production/kustomization.yaml")
document = path.read_text()
for name in ("backend", "frontend"):
    digest = sys.argv[sys.argv.index(f"--{name}") + 1].split("@")[1]
    document = re.sub(
        rf"(opsforge-{name}\n    digest: )sha256:[0-9a-f]{{64}}",
        rf"\g<1>{digest}", document, count=1
    )
if os.environ.get("TEST_MUTATION") == "overlay":
    document += "namespace: wrong\n"
if os.environ.get("TEST_MUTATION") == "file":
    Path("unexpected.txt").write_text("unexpected")
path.write_text(document)
PY
git add .
git -c user.name=Tester -c user.email=test@example.com commit -qm baseline
reset_fixture() {
  git reset --hard -q HEAD
  git clean -fdq
}
reject() {
  if "$policy" "$@"; then
    echo "Unexpected production digest update accepted." >&2
    exit 1
  fi
  reset_fixture
}
"$policy" "$new_backend" "$new_frontend"
grep -Fq "$new_backend" "$path"
grep -Fq "$new_frontend" "$path"
reset_fixture
reject latest "$new_frontend"
TEST_MUTATION=overlay reject "$new_backend" "$new_frontend"
TEST_MUTATION="file" reject "$new_backend" "$new_frontend"
echo 'Production digest preparation tests passed.'
