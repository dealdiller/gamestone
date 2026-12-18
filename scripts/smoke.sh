#!/bin/sh
set -eu
base=${1:?Pass the local URL}

health=$(curl -fsS --max-time 5 --retry 4 --retry-connrefused "$base/healthz")
echo "$health"
echo "$health" | grep -Eq '^\{"status":"ok","environment":"(local|staging|production)"\}$'
if [ -n "${APP_ENV:-}" ]; then
  echo "$health" | grep -Fq "\"environment\":\"$APP_ENV\""
fi
page=$(curl -fsS --max-time 5 "$base/")
echo "$page" | grep -q '<title>Gamestone'
for path in /.env /server.mjs /missing; do
  code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "$base$path")
  if [ "$code" != 404 ]; then
    echo "Expected 404 for $path, got $code" >&2
    exit 1
  fi
done
echo "Gamestone smoke test passed at $base"
