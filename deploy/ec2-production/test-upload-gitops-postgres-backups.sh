#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=upload-gitops-postgres-backups.sh
source "$(dirname "$0")/upload-gitops-postgres-backups.sh"
directory=$(mktemp -d)
trap 'rm -rf "$directory"' EXIT
stem=opsforge-2026-12-25T14-15-21Z
printf 'sample archive' > "$directory/$stem.dump"
digest=$(sha256sum "$directory/$stem.dump" | awk '{print $1}')
printf '%s  %s.dump\n' "$digest" "$stem" > "$directory/$stem.sha256"
printf '%s\n' "$digest" > "$directory/$stem.ready"
size=$(wc -c < "$directory/$stem.dump" | tr -d '[:space:]')
jq -n --arg sha "$digest" --argjson size "$size" '{
  schema: 1, environment: "production", format: "postgres-custom", database: "opsforge",
  created_at: "2026-12-25T14-15-21Z", size_bytes: $size, sha256: $sha,
  image_revision: ("sha256:" + ("a" * 64))
}' > "$directory/$stem.manifest.json"
validate_bundle "$directory" "$stem"
aws() {
  local expected=''
  while (( $# )); do
    if [[ "$1" == --checksum-sha256 ]]; then expected="$2"; shift; fi
    shift
  done
  case "${mock_result:-valid}" in
    valid) printf '%s\tAES256\n' "$expected" ;;
    bad_checksum) printf 'incorrect\tAES256\n' ;;
    bad_encryption) printf '%s\tNone\n' "$expected" ;;
    *) return 1 ;;
  esac
}
for mock_result in bad_checksum bad_encryption failed; do
  if upload_bundle "$directory" "$stem" test-bucket us-east-1; then
    echo "Unexpected successful upload: $mock_result" >&2; exit 1
  fi
  [[ ! -e "$directory/$stem.uploaded" ]]
done
mock_result=valid
upload_bundle "$directory" "$stem" test-bucket us-east-1
[[ -s "$directory/$stem.uploaded" ]]
printf 'corrupted' >> "$directory/$stem.dump"
if validate_bundle "$directory" "$stem"; then
  echo 'Corrupt backup was accepted' >&2; exit 1
fi
if validate_bundle "$directory" '../unexpected'; then
  echo 'Invalid backup name was accepted' >&2; exit 1
fi
for volume_kind in local hostPath; do
  volume=$(jq -n --arg kind "$volume_kind" '{spec:{storageClassName:"local-path",claimRef:{namespace:"opsforge-production",name:"postgres-backups"},($kind):{path:"/test/backup"}}}')
  [[ "$(backup_volume_path <<< "$volume")" == /test/backup ]]
  if backup_volume_path <<< "$(jq '.spec.claimRef.namespace = "opsforge-staging"' <<< "$volume")"; then
    echo 'Cross-namespace backup volume was accepted' >&2; exit 1
  fi
done
echo 'Backup integrity, encryption, volume resolution and failure-path tests passed.'
