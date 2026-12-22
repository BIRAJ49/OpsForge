#!/usr/bin/env bash
set -euo pipefail
root=$(git rev-parse --show-toplevel)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
cat > "$tmp/bin/curl" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
while (( $# )); do
  case "$1" in
    --dump-header) headers=$2; shift 2 ;;
    --output) body=$2; shift 2 ;;
    --connect-timeout|--max-time|--write-out) shift 2 ;;
    *) shift ;;
  esac
done
case "$PROBE_TEST" in
  ready) printf 'HTTP/2 200\r\n' >"$headers"; echo '{"data":{"status":"ready"}}' >"$body"; echo 200 ;;
  challenge) printf 'HTTP/2 403\r\nCF-Mitigated: challenge\r\nServer: cloudflare\r\n' >"$headers"; echo '<html>challenge</html>' >"$body"; echo 403 ;;
  forbidden) printf 'HTTP/2 403\r\nServer: cloudflare\r\n' >"$headers"; echo forbidden >"$body"; echo 403 ;;
  spoofed) printf 'HTTP/2 403\r\ncf-mitigated: challenge\r\nServer: nginx\r\n' >"$headers"; echo forbidden >"$body"; echo 403 ;;
  unavailable) printf 'HTTP/2 503\r\nServer: cloudflare\r\n' >"$headers"; echo unavailable >"$body"; echo 503 ;;
  not_ready) printf 'HTTP/2 200\r\n' >"$headers"; echo '{"data":{"status":"not ready"}}' >"$body"; echo 200 ;;
  network) exit 7 ;;
  *) exit 2 ;;
esac
MOCK
printf '#!/bin/bash\nexit 0\n' > "$tmp/bin/sleep"
chmod +x "$tmp/bin/curl" "$tmp/bin/sleep"
export PATH="$tmp/bin:$PATH"
url=https://opsforge-staging.birajadhikari49.com.np
script="$root/.github/scripts/staging-public-probe.sh"
[[ "$(PROBE_TEST=ready "$script" "$url")" == ready ]]
[[ "$(PROBE_TEST=challenge "$script" "$url")" == cloudflare_challenge ]]
for mode in forbidden spoofed unavailable not_ready network; do
  if PROBE_TEST="$mode" "$script" "$url"; then
    echo "Unexpected success: $mode" >&2
    exit 1
  fi
done
if PROBE_TEST=challenge "$script" https://other.example.com; then
  echo 'Unexpected challenge exception outside the staging hostname' >&2
  exit 1
fi
echo 'Staging public probe tests passed.'
