#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -f web/dist/index.html ]]; then
  npm ci --prefix web
  npm run build --prefix web
fi

export JUJU_WEB_DIST="${JUJU_WEB_DIST:-web/dist}"
export PORT="${PORT:-8000}"
export JUJU_HOSTED_WORKER="${JUJU_HOSTED_WORKER:-0}"

export JUJU_SAMPLE_DATA="${JUJU_SAMPLE_DATA:-0}"
export RESEARCH_ALLOW_LOOPBACK_DEV="${RESEARCH_ALLOW_LOOPBACK_DEV:-0}"

PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

# The existing Railway custom command calls this script directly. Enforce
# the owner startup migration and private readiness even on that path.
if [[ "${JUJU_RUNTIME_ROLE:-}" == "web" ]]; then
  "$PYTHON" -m backend.runtime_preflight
fi
# Authentication callbacks carry single-use PKCE codes in the URL. Avoid
# writing them to Uvicorn access logs; application diagnostics remain enabled.
exec "$PYTHON" -m uvicorn backend.api:app --host 0.0.0.0 --port "$PORT" --no-access-log
