#!/usr/bin/env bash
# Validate the files rendered by scripts/render-generator-fixtures.py, then build each
# sample project with its generated Compose file and check that it answers.
#
# Usage: scripts/validate-generated-files.sh RENDERED_DIR
# Needs Docker with Compose, Helm, curl and jq. actionlint, kubeconform and Terraform run
# from the pinned images below. Set SKIP_SMOKE=1 to skip building and starting the apps.
set -euo pipefail

ACTIONLINT_IMAGE="docker.io/rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667"
KUBECONFORM_IMAGE="ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e"
TERRAFORM_IMAGE="docker.io/hashicorp/terraform:1.17.3@sha256:6d6999dfef9c3b8c2e2b34bd13cd8c5f856b17565933d505c62add4893891a0f"
# Argo CD Application and AppProject schemas, alongside the built-in Kubernetes ones.
CRD_SCHEMAS='https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'

rendered="$(cd "${1:?usage: $0 RENDERED_DIR}" && pwd)"
# The generated Compose files refuse to start without a database password.
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 16)}"
export POSTGRES_PASSWORD
plugin_cache="$(mktemp -d)"
# Terraform runs as root in its container, so its cache may not be removable; that is fine.
trap 'rm -rf "$plugin_cache" 2>/dev/null || true' EXIT

actionlint() {
  docker run --rm --volume "$PWD:/repo" --workdir /repo "$ACTIONLINT_IMAGE" "$@"
}

kubeconform() {
  docker run --rm --interactive --volume "$PWD:/work" --workdir /work "$KUBECONFORM_IMAGE" \
    -strict -summary -schema-location default -schema-location "$CRD_SCHEMAS" "$@"
}

terraform() {
  docker run --rm --volume "$PWD:/work" --workdir /work \
    --volume "$plugin_cache:/plugins" --env TF_PLUGIN_CACHE_DIR=/plugins \
    "$TERRAFORM_IMAGE" "$@"
}

published_port() {
  docker compose config --format json | jq -er --arg service "$1" '.services[$service].ports[0].published'
}

expect_response() {
  local url="$1" expected="$2"
  for _ in $(seq 60); do
    if curl --silent --fail "$url" | grep --quiet --fixed-strings "$expected"; then
      echo "$url answered with $expected"
      return 0
    fi
    sleep 3
  done
  echo "::error::$url did not answer with $expected"
  docker compose logs
  return 1
}

smoke_test() {
  local services
  services="$(docker compose config --services)"
  if ! docker compose up --detach --build --wait --wait-timeout 300; then
    docker compose logs
    return 1
  fi
  if grep --quiet --line-regexp backend <<<"$services"; then
    expect_response "http://localhost:$(published_port backend)/health" ok
  fi
  if grep --quiet --line-regexp frontend <<<"$services"; then
    # The frontend is built with the API URL from the generated build arguments.
    local api_url
    api_url="$(docker compose config --format json | jq -er '.services.frontend.build.args.VITE_API_URL')"
    expect_response "http://localhost:$(published_port frontend)/" "data-api-url=\"$api_url\""
  fi
  docker compose down --volumes --remove-orphans
}

for project in "$rendered"/*/; do
  name="$(basename "$project")"
  echo "::group::$name"
  cd "$project"

  actionlint .github/workflows/ci-cd.yml
  docker compose config --quiet
  kubeconform k8s argocd
  helm lint --strict helm
  helm template "$name" helm --namespace "$name" | kubeconform -
  terraform -chdir=terraform fmt -check -diff
  terraform -chdir=terraform init -backend=false -input=false -no-color >/dev/null
  terraform -chdir=terraform validate -no-color

  if [[ "${SKIP_SMOKE:-0}" != "1" ]]; then
    smoke_test
  fi
  echo "::endgroup::"
done
echo "Generated files for $(find "$rendered" -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ') sample projects are valid."
