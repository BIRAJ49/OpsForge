#!/usr/bin/env bash
set -euo pipefail

policy="$(git rev-parse --show-toplevel)/.github/scripts/release-branch-policy.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q
git -c user.name=Tester -c user.email=test@example.com commit -q --allow-empty -m base
sha=$(git rev-parse HEAD)
export GITHUB_REPOSITORY=test/repo
pass() { "$policy" "$@"; }
reject() {
  if "$policy" "$@"; then
    echo "Unexpected promotion allowed: $*" >&2
    exit 1
  fi
}
pass dev feature fork/repo "$sha" true
pass staging dev test/repo "$sha" ""
reject staging dev test/repo "$sha" true
reject staging feature test/repo "$sha" ""
reject main dev test/repo "$sha" ""
pass main dev test/repo "$sha" true
reject main staging test/repo "$sha" true
reject main dev fork/repo "$sha" true
reject main dev test/repo not-a-sha true
echo different > changed.txt
git add changed.txt
git -c user.name=Tester -c user.email=test@example.com commit -q -m changed-tree
reject main dev test/repo "$sha" true
echo "Release branch policy tests passed."
