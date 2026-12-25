# Legacy sample-data demo

The Expo apps in the repository root (`src/`) and `mobile/` still contain
fictional sample fixtures used by earlier prototypes. Those fixtures are
**not** part of the live Juju experience.

## Default live path

- Web app: `web/`
- Research API: FastAPI `/api/slate`, `/api/games/...`, `/api/ask`, `/api/feed`, `/api/learning`, `/api/performance`
- Worker: `python -m backend.worker`

The live path reads append-only saved snapshots and frozen pregame decisions.
If no snapshot exists, the slate is empty or unavailable. Sample quotes,
fictional injuries, and authored probabilities are never substituted.

## Demo path

- Root Expo app: `npm start` / `npm run web` — NFL/NCAAF sample picks
- `mobile/` — briefing replay plus a separately labeled live research client

Keep demo routes and fixtures behind their own entry points. Do not point the
web app at `src/demo.ts` or treat a missing live feed as a demo board.
