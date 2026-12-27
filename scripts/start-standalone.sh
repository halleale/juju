#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export JUJU_WORKER_INTERVAL="${JUJU_WORKER_INTERVAL:-300}"
case "$JUJU_RUNTIME_ROLE" in
  web) exec bash scripts/start-hosted.sh ;;
  worker)
    python3 -m backend.runtime_preflight
    args=()
    if [[ "${JUJU_WORKER_EXECUTION:-continuous}" == "cron" ]]; then
      args+=(--once)
    fi
    if [[ "${JUJU_LIVE_COLLECTION:-0}" == "1" ]]; then
      args+=(--collect)
    fi
    exec python3 -m backend.worker "${args[@]}" ;;
  *) exit 1 ;;
esac
