#!/usr/bin/env bash
# Write Electricity Billing NZ's rates for every half-hour from SINCE to three
# days from now into data/tariff.jsonl, for backtest.py to price with. Runs
# ha_tariff.py inside the Home Assistant container over SSH, read-only.
# Usage: ./export_tariff.sh [SINCE] [ssh-host] [entry-title]
#        (defaults 2026-08-01, homeassistant.local, the only entry)
# Rerun after changing the integration's rates, or to extend the range.
set -euo pipefail

SINCE="${1:-2026-08-01}"
HOST="${2:-homeassistant.local}"
TITLE="${3:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$HERE/data"
trap 'rm -f "$HERE/data/tariff.jsonl.tmp"' EXIT

# Single-quote for the remote shell, escaping any ' inside.
quote() { printf "'%s'" "$(printf %s "$1" | sed "s/'/'\\\\''/g")"; }

args=$(quote "$SINCE")
[[ -n $TITLE ]] && args+=" $(quote "$TITLE")"
ssh -o BatchMode=yes "$HOST" "sudo -n docker exec -i homeassistant python - $args" \
  <"$HERE/ha_tariff.py" >"$HERE/data/tariff.jsonl.tmp"
mv "$HERE/data/tariff.jsonl.tmp" "$HERE/data/tariff.jsonl"

echo "$(wc -l <"$HERE/data/tariff.jsonl" | tr -d ' ') half-hours"
