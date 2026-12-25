#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export JUJU_BUILDING=1

if ! command -v npm >/dev/null 2>&1; then
  echo "npm is required to build the web app" >&2
  exit 1
fi

npm ci --prefix web
npm run build --prefix web
test -f web/dist/index.html
rm -rf public
mkdir -p public
cp -R web/dist/. public/
test -f public/index.html
# A root HTML document keeps a static fallback from serving the Expo index.ts entry.
cp web/dist/index.html index.html
test -f index.html
