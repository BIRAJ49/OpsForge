#!/usr/bin/env bash
# Public edge signal, used only after the authenticated SSM origin verifier succeeds.
# A Cloudflare Free Bot Fight Mode challenge is not evidence of public readiness.
set -euo pipefail
url=${1:?HTTPS staging URL required}
[[ "$url" =~ ^https://[a-z0-9]+([.-][a-z0-9]+)+$ ]] || exit 1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for attempt in 1 2 3; do
  if status=$(curl --silent --show-error --connect-timeout 5 --max-time 15 \
      --dump-header "$tmp/headers" --output "$tmp/body" --write-out '%{http_code}' \
      "$url/api/health/ready"); then
    if [[ "$status" == 200 ]] && jq -e '.data.status == "ready"' "$tmp/body" >/dev/null 2>&1; then
      echo ready
      exit 0
    fi
    if [[ "$url" == https://opsforge-staging.birajadhikari49.com.np && "$status" == 403 ]] &&
      grep -qiE '^cf-mitigated:[[:blank:]]*challenge[[:space:]]*$' "$tmp/headers" &&
      grep -qiE '^server:[[:blank:]]*cloudflare[[:space:]]*$' "$tmp/headers"; then
      echo 'Cloudflare challenged the public probe; public readiness NOT verified. Verify the staging URL manually before promotion.' >&2
      echo cloudflare_challenge
      exit 0
    fi
    echo "Public readiness probe failed (HTTP $status)." >&2
  else
    echo 'Public readiness probe failed (TLS/network error).' >&2
  fi
  if (( attempt < 3 )); then sleep 3; fi
done
exit 1
