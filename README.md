# Juju — web-first AI sports betting research agent

Juju is a three-league research agent for **NFL**, **NBA**, and **men's college basketball**. It freezes exact pregame offers, keeps an append-only audit trail, grades those original quotes, and explains the sourced case without inventing prices, injuries, or probabilities.

Public picks stay gated until a league beats the market out of sample. Market comparisons are not forecasts; unvalidated assessments are explicitly research-only.

For the provider-independent deployment, see [standalone rollout](STANDALONE.md) and [offline migration](LEGACY_IMPORT.md). Live collection is disabled by default.

The production client is the **web app** in `web/`. It talks to a FastAPI research contract so a later mobile app can reuse the same API. The older Expo sample-data demos remain in the repo root and `mobile/` and are isolated from the live path. See [docs/DEMO.md](docs/DEMO.md).

## Architecture

1. **Collectors and worker** (`backend/agent_cycle.py`, `backend/worker.py`) save timestamped spread snapshots, official availability, and frozen decisions 60–75 minutes before start when the window is met.
2. **Append-only store** (`backend/store.py`) uses SQLite by default. Set `DATABASE_URL` for PostgreSQL. Historical snapshots are never overwritten.
3. **Grounded reasoning** (`backend/reasoning.py`, `backend/research_pipeline.py`) runs an auditable market → matchup → bull/bear → sizing trace. Without `JUJU_LLM_API_KEY`, a deterministic writer is used.
4. **Closed-loop learning** tracks segmented CLV/Brier/ROI, champion vs shadow challenger versions, and process-vs-variance lessons. Promotion is API/UI gated and never auto-applied.
5. **Worker re-evaluation** (`backend/worker.py`, `backend/reeval.py`) watches line moves, injury flips, and `next_check` windows, then writes Agent Feed events.
6. **Web app** (`web/`) shows today's slate, research traces, Agent Feed, Ask Juju, and the Learning Lab.

Missing data is never treated as healthy, quiet, or a pass.

## Run locally

Requires Python 3.12+ and Node 22+.

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
RESEARCH_ALLOW_LOOPBACK_DEV=1 .venv/bin/python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
```

In another terminal:

```sh
cd web
npm ci
npm run dev
```

Open the Vite URL (default `http://127.0.0.1:5173`). The dev server proxies `/api` and `/health` to the FastAPI process. Loopback development does not put a shared service token in the browser.

To serve the production web bundle and API on one port:

```sh
npm run build:hosted
JUJU_SAMPLE_DATA=1 npm run start:hosted
```

Open `http://127.0.0.1:8000`.

Collect or replay research without publishing picks:

```sh
.venv/bin/python -m backend.worker --db .data/research.sqlite --once
.venv/bin/python -m backend.agent_cycle --db .data/research.sqlite
```

The standalone worker requires explicit worker mode, PostgreSQL, a reconciled shared provider-control row, and a deliberate activation flag. Adding API keys or visiting the web app does not start collection. Reads never spend provider credits.

## Environment

| Variable | Purpose | If unset |
| --- | --- | --- |
| `ODDS_API_KEY` | Live spread/score collection across US books and Pinnacle | Saved snapshots only; no fictional odds |
| `CRON_SECRET` | Shared secret for `/api/cron/cycle` | Cron requests are rejected |
| `JUJU_LLM_API_KEY` | Optional grounded LLM writer | Deterministic cited briefing |
| `OPENAI_API_KEY` | Fallback LLM key and live web research when `JUJU_LLM_API_KEY` is unset | Same deterministic writer; web research stays unavailable |
| `JUJU_RESEARCH_MODEL` | OpenAI Responses model for live web research | `gpt-4.1-mini`, with a fallback model if that name is rejected |
| `DATABASE_URL` | PostgreSQL | SQLite at `RESEARCH_DB_PATH` |
| `JUJU_AUTH_SECRET`, `JUJU_OWNER_PASSWORD` | Per-user web login for local/self-hosted runs | Loopback dev or service token |
| `JUJU_SAMPLE_DATA=1` | Labeled offline sample slate when live odds are absent | Empty coverage states |
| `JUJU_RESEARCH_SERVICE_TOKEN` | Server-to-server access | Do not ship this to a client |
| `JUJU_TRUSTED_GATEWAY=1` | Trust `X-Juju-User` only with `JUJU_GATEWAY_SECRET` | Header ignored |
| `JUJU_GATEWAY_SECRET` | Shared secret a reverse proxy must send as `X-Juju-Gateway-Secret` | Gateway identity stays off |
| `JUJU_WEEKLY_POSTMORTEM=1` | Monday miss review and lesson capture | Set `0` to skip the weekly write |

See [.env.example](.env.example) and [backend/README.md](backend/README.md).

## Tests

```sh
python -m unittest discover -s backend/tests -v
cd web && npm ci && npm run typecheck && npm test && npm run build
```

Legacy Expo tests remain available with `npm test` at the repo root and in `mobile/`.

## Production

Build the image with `docker build -t juju .`. The container serves the web bundle and `/api/*` on one port with collection disabled by default:

```sh
docker run --env-file .env -p 8000:8000 juju
```

A portable web service and separate worker configuration is available in `compose.standalone.yml`. See [standalone rollout](STANDALONE.md) for the required deployment and validation gates.

Use PostgreSQL, TLS, and either per-user login or a trusted auth gateway for self-hosted runs. On a private Grok Build publish, Grok Bot sign-in is the access gate and `cursor-app.json` requests the hosted Postgres database. Keep provider keys and `JUJU_AUTH_SECRET` on the server.

## Invariants

- Never overwrite historical snapshots or frozen offers.
- Never treat missing injury, minutes, ratings, or market data as healthy, quiet, or average.
- Never invent lines, prices, injuries, or cover probabilities.
- Grade the exact saved offer, including pushes.
- Keep public picks gated; shadow output is labeled unpublished.
