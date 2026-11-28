#!/usr/bin/env bash
set -euo pipefail

port=${APP_PORT:-8080}
url="http://127.0.0.1:${port}/api/client-logs"
origin="http://localhost:${port}"
body='{"entries":[]}'
for ((i=1; i<=61; i++)); do
  status=$(curl -sS -o /dev/null -w '%{http_code}' -H "Origin: $origin" -H 'Content-Type: application/json' -d "$body" "$url")
  if (( i <= 60 )); then
    [[ "$status" == 202 ]] || { echo "Request $i: expected 202, got $status" >&2; exit 1; }
  else
    [[ "$status" == 429 ]] || { echo "Request $i: expected 429, got $status" >&2; exit 1; }
  fi
done
status=$(curl -sS -o /dev/null -w '%{http_code}' -H "Origin: $origin" -H 'Content-Type: application/json' -H 'X-Forwarded-For: 1.2.3.4' -d "$body" "$url")
[[ "$status" == 429 ]] || { echo "Spoofed X-Forwarded-For bypassed rate limit: $status" >&2; exit 1; }
if curl -sS --max-time 2 -o /dev/null http://127.0.0.1:8000/health 2>/dev/null; then
  echo 'Backend port 8000 is reachable' >&2
  exit 1
fi
