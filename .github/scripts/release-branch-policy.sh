#!/usr/bin/env bash
set -euo pipefail

base=${1:?base branch required}
head=${2:?head branch required}
head_repo=${3:?head repository required}
head_sha=${4:?head SHA required}
mode=${5:-}
repository=${GITHUB_REPOSITORY:?repository required}

case "$base" in
  dev) exit 0 ;;
  staging)
    [[ "$mode" != true && "$head" == dev && "$head_repo" == "$repository" ]] || exit 1
    ;;
  main)
    expected=staging
    if [[ "$mode" == true ]]; then expected=dev; fi
    [[ "$head" == "$expected" && "$head_repo" == "$repository" && "$head_sha" =~ ^[0-9a-f]{40}$ ]] || exit 1
    [[ "$(git rev-parse 'HEAD^{tree}')" == "$(git rev-parse "$head_sha^{tree}")" ]] || exit 1
    if [[ "$mode" != true ]]; then
      "$(dirname "$0")/staging-release.sh" "$head_sha" "${RUNNER_TEMP:?runner temp required}/staged"
    fi
    ;;
  *) echo "Unexpected release target: $base" >&2; exit 1 ;;
esac
