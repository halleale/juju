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
export JUJU_HOSTED_WORKER="${JUJU_HOSTED_WORKER:-1}"

if [[ -z "${ODDS_API_KEY:-}" && "${JUJU_SAMPLE_DATA:-}" != "0" ]]; then
  export JUJU_SAMPLE_DATA=1
fi

if [[ -z "${CURSOR_APP_ID:-}" ]]; then
  export RESEARCH_ALLOW_LOOPBACK_DEV="${RESEARCH_ALLOW_LOOPBACK_DEV:-1}"
fi

PYTHON="${ROOT}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

exec "$PYTHON" -m uvicorn backend.api:app --host 0.0.0.0 --port "$PORT"
