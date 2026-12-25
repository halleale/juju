# Juju web app

Production-facing research client for NFL, NBA, and men's college basketball.

```sh
npm ci
npm run dev
```

The Vite server proxies API calls to `http://127.0.0.1:8000`. Start the FastAPI backend first with `RESEARCH_ALLOW_LOOPBACK_DEV=1`.

```sh
npm run typecheck
npm test
npm run build
```

This app reads `/api/slate`, `/api/games/...`, `/api/ask`, `/api/feed`, `/api/learning`, `/api/bankroll`, and `/api/performance`. It never loads the legacy Expo sample fixtures.
