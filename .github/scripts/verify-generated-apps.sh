#!/usr/bin/env bash
# Start sample apps from their generated files: with Docker Compose, then in Kubernetes.
set -euo pipefail

cluster=generated-apps
work=$(mktemp -d)
# A separate configuration, so that no other cluster can be changed by accident.
export KUBECONFIG="$work/kubeconfig"
# kind can only load images that hold nothing but the image itself.
export BUILDX_NO_DEFAULT_ATTESTATIONS=1

finish() {
  status=$?
  if (( status != 0 )); then
    if [[ ${compose+set} ]]; then "${compose[@]}" logs || true; fi
    kind export logs "$work/logs" --name "$cluster" || true
    tail -n 20 "$work"/logs/*/containers/sample-*.log || true
    kubectl get pods --all-namespaces || true
    kubectl get events --all-namespaces --field-selector type=Warning || true
  fi
  kind delete cluster --name "$cluster" || true
  rm -rf "$work"
  exit "$status"
}
trap finish EXIT

# A pod reaches a new service only a moment after the deployment is available.
answers() {
  local path=$1 text=$2
  for _ in {1..20}; do
    if kubectl get --raw "$path" | grep "$text"; then return 0; fi
    sleep 1
  done
  return 1
}

python "$(dirname "$0")/write-sample-apps.py" "$work/apps"
kind create cluster --name "$cluster" --wait 2m

for app in "$work"/apps/*; do
  name=$(basename "$app")
  compose=(docker compose --file "$app/docker-compose.yml" --project-name "$name")

  echo "== $name with Docker Compose"
  "${compose[@]}" up --build --detach
  for manifest in "$app"/k8s/*-deployment.yaml; do
    role=$(basename "$manifest" -deployment.yaml)
    port=$(yq '.spec.template.spec.containers[0].ports[0].containerPort' "$manifest")
    address=$("${compose[@]}" port "$role" "$port")
    curl --fail --silent --show-error --max-time 5 \
      --retry 20 --retry-delay 1 --retry-all-errors "http://localhost:${address##*:}/" | grep running
    if [[ $role == frontend ]]; then
      # Reloading a page of the app must not end in "not found".
      curl --fail --silent --show-error --max-time 5 "http://localhost:${address##*:}/a/page" | grep running
    fi
    if [[ $role == frontend && -f $app/frontend/proxy.conf.json ]]; then
      # The page gets its data from the backend, through its own address.
      curl --fail --silent --show-error --max-time 5 "http://localhost:${address##*:}/api" | grep '"status"'
    fi
    image=$(yq '.spec.template.spec.containers[0].image' "$manifest")
    docker tag "$name-$role" "$image"
    kind load docker-image "$image" --name "$cluster"
    # The image is on the node, not in a registry.
    sed -i 's/imagePullPolicy: Always/imagePullPolicy: Never/' "$manifest"
  done
  "${compose[@]}" down

  echo "== $name in Kubernetes"
  namespace=$(yq '.metadata.name' "$app/k8s/namespace.yaml")
  kubectl apply --filename "$app/k8s/namespace.yaml"
  # The strictest built-in policy refuses pods that may run as root.
  kubectl label namespace "$namespace" pod-security.kubernetes.io/enforce=restricted
  kubectl apply --filename "$app/k8s"
  helm template "$name" "$app/helm" --namespace "$namespace" |
    kubectl apply --dry-run=server --filename -
  kubectl wait deployment --all --namespace "$namespace" --for=condition=Available --timeout=3m
  for manifest in "$app"/k8s/*-deployment.yaml; do
    service=$(yq '.metadata.name' "$manifest")
    port=$(service="$service" yq \
      'select(.metadata.name == strenv(service)) | .spec.ports[0].port' "$app/k8s/services.yaml")
    kubectl get --raw "/api/v1/namespaces/$namespace/services/$service:$port/proxy/" | grep running
    if [[ $service == *-frontend && -f $app/frontend/proxy.conf.json ]]; then
      answers "/api/v1/namespaces/$namespace/services/$service:$port/proxy/api" '"status"'
    fi
  done
done
