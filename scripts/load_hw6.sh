#!/bin/sh
# Run only against the dedicated local kind node. Preserve the k6 exit code.
set -eu
cd "$(dirname "$0")/.."
replicas=${1:-3}
case "$replicas" in 2|3) ;; *) echo "Usage: sh scripts/load_hw6.sh [2|3]" >&2; exit 2 ;; esac
mkdir -p output/hw6
report="output/hw6/load-$replicas.json"
status=0
docker run --rm -i --network kind -e K6_NO_USAGE_REPORT=true -e REPLICAS="$replicas" \
    grafana/k6:1.3.0 run --quiet - < scripts/load_hw6.js > "$report" || status=$?
cat "$report"
exit "$status"
