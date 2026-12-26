#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export JUJU_WORKER_INTERVAL="${JUJU_WORKER_INTERVAL:-300}"
python3 -m backend.runtime_preflight
case "$JUJU_RUNTIME_ROLE" in
  web) exec bash scripts/start-hosted.sh ;;
  worker) exec python3 -m backend.worker --collect ;;
  *) exit 1 ;;
esac
