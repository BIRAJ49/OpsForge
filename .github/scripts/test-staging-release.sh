#!/usr/bin/env bash
set -euo pipefail
root=$(git rev-parse --show-toplevel)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GITHUB_REPOSITORY=test/repo
export TEST_SHA
TEST_SHA=$(git rev-parse HEAD)
export TEST_TREE
TEST_TREE=$(git rev-parse "HEAD^{tree}")
export TEST_TMP="$tmp"
mkdir -p "$tmp/bin"
cat > "$tmp/bin/gh" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
case "$*" in
  *actions/workflows/build.yml/runs*)
    conclusion=success
    [[ "$TEST_MODE" != failed ]] || conclusion=failure
    jq -n --arg sha "$TEST_SHA" --arg result "$conclusion" '{workflow_runs:[{id:42,run_attempt:1,head_sha:$sha,head_branch:"staging",conclusion:$result,event:"push",created_at:"2026-01-01T00:00:00Z"}]}'
    ;;
  *actions/runs/42/attempts/1/jobs*)
    conclusion=success
    [[ "$TEST_MODE" != skipped ]] || conclusion=skipped
    jq -n --arg result "$conclusion" '{jobs:[{name:"Deploy verified images to staging EC2",conclusion:$result,steps:[{name:"Upload staging release manifest",conclusion:"success"}]}]}'
    ;;
  *actions/runs/42/artifacts*)
    expired=false
    [[ "$TEST_MODE" != expired ]] || expired=true
    jq -n --arg name "staging-release-$TEST_SHA-1" --argjson expired "$expired" '{artifacts:[{name:$name,expired:$expired}]}'
    ;;
  *"run download 42"*)
    dest="${*: -1}"
    tree="$TEST_TREE"
    [[ "$TEST_MODE" != mismatch ]] || tree=incorrect
    digest="sha256:$(printf 'a%.0s' {1..64})"
    [[ "$TEST_MODE" != invalid_digest ]] || digest=latest
    origin=true
    [[ "$TEST_MODE" != origin_failed ]] || origin=false
    public=ready
    [[ "$TEST_MODE" != challenge ]] || public=cloudflare_challenge
    [[ "$TEST_MODE" != unknown_probe ]] || public=unknown
    jq -n --arg sha "$TEST_SHA" --arg tree "$tree" --arg digest "$digest" --argjson origin "$origin" --arg public "$public" '{release_sha:$sha,source_tree:$tree,run_id:"42",run_attempt:"1",backend_digest:$digest,frontend_digest:$digest,origin_verified:$origin,public_probe:$public}' > "$dest/release.json"
    ;;
  *) exit 2 ;;
esac
MOCK
chmod +x "$tmp/bin/gh"
export PATH="$tmp/bin:$PATH"
TEST_MODE=success "$root/.github/scripts/staging-release.sh" "$TEST_SHA" "$tmp/success"
TEST_MODE=challenge "$root/.github/scripts/staging-release.sh" "$TEST_SHA" "$tmp/challenge"
for mode in failed skipped expired mismatch invalid_digest origin_failed unknown_probe; do
  if TEST_MODE="$mode" "$root/.github/scripts/staging-release.sh" "$TEST_SHA" "$tmp/$mode"; then
    echo "Unexpected promotion success: $mode" >&2
    exit 1
  fi
done
echo "Staging promotion tests passed (two valid outcomes and seven rejection cases)."
