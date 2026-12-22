#!/usr/bin/env bash
# Resolve the immutable manifest from the successful staging workflow for this exact commit.
set -euo pipefail
candidate=${1:?staging commit SHA required}
destination=${2:?manifest destination required}
[[ "$candidate" =~ ^[0-9a-f]{40}$ ]]
repo=${GITHUB_REPOSITORY:?}
tree=$(git rev-parse "$candidate^{tree}")
runs=$(gh api --method GET "repos/$repo/actions/workflows/build.yml/runs" \
  -f branch=staging -f head_sha="$candidate" -F per_page=100)
# Only the newest run for the candidate may authorize promotion. A pending or failed
# rerun must not silently fall back to a prior deployment.
while IFS=$'\t' read -r run attempt; do
  [[ "$run" =~ ^[0-9]+$ && "$attempt" =~ ^[0-9]+$ ]] || continue
  jobs=$(gh api "repos/$repo/actions/runs/$run/attempts/$attempt/jobs?per_page=100")
  jq -e '.jobs | any(.name == "Deploy verified images to staging EC2" and .conclusion == "success" and any(.steps[]; .name == "Upload staging release manifest" and .conclusion == "success"))' <<<"$jobs" >/dev/null || continue
  artifact="staging-release-$candidate-$attempt"
  artifacts=$(gh api "repos/$repo/actions/runs/$run/artifacts?per_page=100")
  jq -e --arg name "$artifact" '.artifacts | any(.name == $name and .expired == false)' <<<"$artifacts" >/dev/null || continue
  mkdir -p "$destination"
  gh run download "$run" --repo "$repo" --name "$artifact" --dir "$destination"
  jq -e --arg sha "$candidate" --arg tree "$tree" --arg run "$run" --arg attempt "$attempt" '
    .release_sha == $sha and .source_tree == $tree and
    .run_id == $run and .run_attempt == $attempt and
    .origin_verified == true and
    (.public_probe == "ready" or .public_probe == "cloudflare_challenge") and
    (.backend_digest | test("^sha256:[0-9a-f]{64}$")) and
    (.frontend_digest | test("^sha256:[0-9a-f]{64}$"))
  ' "$destination/release.json" >/dev/null
  echo "Verified successful staging deployment: $candidate (run $run, attempt $attempt)"
  if [[ "$(jq -r '.public_probe' "$destination/release.json")" == cloudflare_challenge ]]; then
    echo "::warning::Origin and immutable images verified; Cloudflare challenged the public probe. Independently verify public readiness before merging to production."
  fi
  exit 0
done < <(jq -r --arg sha "$candidate" '[.workflow_runs[] | select(.head_sha == $sha and .head_branch == "staging" and (.event == "push" or .event == "workflow_dispatch"))] | sort_by(.created_at, .id) | reverse | first // empty | select(.conclusion == "success") | [.id, .run_attempt] | @tsv' <<<"$runs")
echo "No successful staging deployment and unexpired release manifest for $candidate. Run staging CI and deploy before promoting." >&2
exit 1
