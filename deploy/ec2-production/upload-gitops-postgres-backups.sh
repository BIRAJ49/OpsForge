#!/usr/bin/env bash
# Export only completed production-namespace bundles to the existing S3 bucket.
set -euo pipefail
umask 077

readonly production_root=/opt/opsforge-production
readonly storage_root=/var/lib/rancher/k3s/storage
readonly expected_namespace=opsforge-production
readonly checksum_pattern='^[0-9a-f]{64}$'

validate_bundle() {
  local directory="$1" stem="$2" suffix file expected digest marker manifest created size
  [[ "$stem" =~ ^opsforge-[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}Z$ ]] || return 1
  for suffix in dump sha256 manifest.json ready; do
    file="$directory/$stem.$suffix"
    [[ -f "$file" && ! -L "$file" && -s "$file" ]] || return 1
  done
  expected=$(awk 'NR == 1 {print $1}' "$directory/$stem.sha256") || return 1
  marker=$(<"$directory/$stem.ready")
  [[ "$expected" =~ $checksum_pattern && "$marker" == "$expected" ]] || return 1
  digest=$(sha256sum "$directory/$stem.dump" | awk '{print $1}') || return 1
  [[ "$digest" == "$expected" ]] || return 1
  manifest="$directory/$stem.manifest.json"
  created="${stem#opsforge-}"
  size=$(wc -c < "$directory/$stem.dump" | tr -d '[:space:]') || return 1
  jq -e --arg digest "$digest" --arg created "$created" --argjson size "$size" '
    .schema == 1 and .environment == "production" and .format == "postgres-custom"
    and .database != null and (.database | test("^[A-Za-z0-9_-]+$"))
    and .created_at == $created and .sha256 == $digest and .size_bytes == $size
    and (.image_revision | test("^sha256:[a-f0-9]{64}$"))
  ' "$manifest" >/dev/null || return 1
}

upload_object() {
  local file="$1" key="$2" bucket="$3" region="$4" checksum metadata encryption remote_checksum
  checksum=$(openssl dgst -sha256 -binary "$file" | base64 | tr -d '\r\n') || return 1
  # The original instance role can put objects but cannot read or head them.
  # S3 validates the supplied checksum and returns the stored checksum/encryption.
  metadata=$(aws s3api put-object --bucket "$bucket" --key "$key" --region "$region" \
    --body "$file" --if-none-match '*' --checksum-algorithm SHA256 \
    --checksum-sha256 "$checksum" --query '[ChecksumSHA256,ServerSideEncryption]' --output text) || return 1
  read -r remote_checksum encryption <<< "$metadata"
  [[ "$remote_checksum" == "$checksum" ]] || return 1
  [[ "$encryption" == AES256 || "$encryption" == aws:kms || "$encryption" == aws:kms:dsse ]]
}

upload_bundle() {
  local directory="$1" stem="$2" bucket="$3" region="$4" prefix suffix run_id marker
  validate_bundle "$directory" "$stem" || { echo "Invalid backup bundle: $stem" >&2; return 1; }
  # A unique attempt path avoids overwriting a partially uploaded immutable bundle.
  run_id=$(openssl rand -hex 8) || return 1
  prefix="postgres/production/$stem/$(date -u +%Y%m%dT%H%M%S)-$run_id"
  for suffix in dump sha256 manifest.json; do
    upload_object "$directory/$stem.$suffix" "$prefix/$stem.$suffix" "$bucket" "$region" || return 1
  done
  marker=$(mktemp "$directory/.$stem.uploaded.XXXXXX") || return 1
  if ! printf 'uploaded_at=%s\nobject_prefix=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$prefix" > "$marker" ||
     ! mv "$marker" "$directory/$stem.uploaded"; then
    rm -f -- "$marker"
    return 1
  fi
  echo "Uploaded complete checksummed production backup: $stem"
}

backup_volume_path() {
  jq -er 'select(.spec.storageClassName == "local-path" and
     .spec.claimRef.namespace == "opsforge-production" and .spec.claimRef.name == "postgres-backups") |
     (.spec.local.path // .spec.hostPath.path) | select(type == "string" and length > 0)'
}

backup_directory() {
  local pv path resolved
  pv=$(k3s kubectl -n "$expected_namespace" get pvc postgres-backups -o jsonpath='{.spec.volumeName}')
  [[ "$pv" =~ ^pvc-[a-f0-9-]+$ ]] || return 1
  path=$(k3s kubectl get pv "$pv" -o json | backup_volume_path) || return 1
  resolved=$(realpath -e "$path") || return 1
  [[ "$resolved" == "$storage_root/"* && "$(basename "$resolved")" == *"_opsforge-production_postgres-backups" ]] || return 1
  [[ -d "$resolved/ready" && ! -L "$resolved/ready" ]] || return 1
  printf '%s\n' "$resolved/ready"
}

main() {
  local bucket region directory marker stem failed=0 recent=false
  cd "$production_root"
  IFS= read -r bucket < backup-bucket
  IFS= read -r region < aws-region
  [[ "$bucket" =~ ^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$ && "$region" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]] || return 1
  directory=$(backup_directory) || { echo 'Production backup PVC not ready.' >&2; return 1; }
  while IFS= read -r marker; do
    stem=$(basename "$marker" .ready)
    [[ ! -e "$directory/$stem.uploaded" ]] || continue
    upload_bundle "$directory" "$stem" "$bucket" "$region" || failed=1
  done < <(find "$directory" -maxdepth 1 -type f -name '*.ready' -print | sort)
  # The reviewed CronJob runs every six hours. A stale backup is a failed service,
  # not a successful no-op, even if previous objects exist.
  while IFS= read -r marker; do
    stem=$(basename "$marker" .ready)
    if [[ -f "$directory/$stem.uploaded" && ! -L "$directory/$stem.uploaded" ]]; then
      recent=true
      break
    fi
  done < <(find "$directory" -maxdepth 1 -type f -name '*.ready' -mmin -480 -print)
  if [[ "$recent" == false ]]; then
    echo 'No verified off-node PostgreSQL backup in the previous eight hours.' >&2
    failed=1
  fi
  return "$failed"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
