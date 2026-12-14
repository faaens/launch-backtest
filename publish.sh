#!/usr/bin/env bash
# Rerun the backtest on the candles fetched so far and push docs/results.json, every N seconds.
# Usage: ./publish.sh ../launch-survival/survival.db candles.db 3600
set -euo pipefail
uni="${1:-../launch-survival/survival.db}"; candles="${2:-candles.db}"; every="${3:-3600}"
while true; do
  python -m backtest.run "$uni" "$candles" docs/results.json
  if ! git diff --quiet -- docs/results.json; then
    git add docs/results.json && git commit -qm "Refresh results" && git push -q || echo "push failed, will retry"
  fi
  sleep "$every"
done
