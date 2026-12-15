#!/bin/bash
set -euo pipefail

backup_label=${1:-daily}
if [[ ! "$backup_label" =~ ^([0-9a-f]{40}|daily)$ ]]; then
  echo "Use a release SHA or daily as the backup label." >&2
  exit 1
fi

cd /opt/opsforge-production
umask 077
IFS= read -r backup_bucket < backup-bucket
IFS= read -r aws_region < aws-region
if [[ ! "$backup_bucket" =~ ^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$ ||
      ! "$aws_region" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]]; then
  echo "Set the backup bucket and AWS region for OpsForge production." >&2
  exit 1
fi

database=$(docker ps --filter label=com.docker.compose.project=opsforge-production \
  --filter label=com.docker.compose.service=postgres --format '{{.ID}}')
if [[ ! "$database" =~ ^[0-9a-f]{12,64}$ ]]; then
  echo "Expected one running OpsForge PostgreSQL container." >&2
  exit 1
fi

backup_file=$(mktemp)
trap 'rm -f "$backup_file"' EXIT
# Expand the database settings inside the PostgreSQL container.
# shellcheck disable=SC2016
docker exec -u postgres "$database" sh -ec \
  'pg_dump --format=custom --username="$POSTGRES_USER" "$POSTGRES_DB"' > "$backup_file"
test -s "$backup_file"
backup_key="postgres/$(date -u +%Y%m%dT%H%M%S)-$backup_label.dump"
aws s3 cp "$backup_file" "s3://$backup_bucket/$backup_key" --region "$aws_region" --only-show-errors
