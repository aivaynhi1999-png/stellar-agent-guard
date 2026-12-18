#!/usr/bin/env bash
# One-command demo: start the x402 service and the dashboard (unless already running),
# then run the sample agent through all scenarios.
# Testnet only. No real funds. Test keys are read from ~/.config/stellar/identity (outside this folder).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  python3 -m venv .venv
  .venv/bin/pip install --quiet "stellar-sdk==17.0.2" requests
fi
mkdir -p data
export X402_PORT="${X402_PORT:-8788}" PORT="${PORT:-8787}"
PIDS=()
if ! curl -sf "http://127.0.0.1:$X402_PORT/health" >/dev/null; then
  $PY server/x402_service.py > data/x402_service.log 2>&1 &
  PIDS+=($!)
fi
if ! curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null; then
  $PY server/dashboard_server.py > data/server.log 2>&1 &
  PIDS+=($!)
fi
trap 'for p in "${PIDS[@]:-}"; do [ -n "$p" ] && kill "$p" 2>/dev/null || true; done' EXIT
for i in $(seq 1 30); do curl -sf "http://127.0.0.1:$X402_PORT/health" >/dev/null && break; sleep 0.5; done
echo "Dashboard: http://127.0.0.1:$PORT   x402 service: http://127.0.0.1:$X402_PORT"
$PY scripts/run_x402_agent_demo.py || true
echo
if [ ${#PIDS[@]} -eq 0 ]; then
  echo "Services were already running. Open http://127.0.0.1:$PORT to see the dashboard."
  exit 0
fi
echo "Open http://127.0.0.1:$PORT to see the dashboard. Press Ctrl+C to stop."
wait
