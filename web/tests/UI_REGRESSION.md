# Juju UI regression testing

The `ui-regression` GitHub Actions job runs every pull request and main push using a built production web bundle, pinned Chromium and WebKit, deterministic time and synthetic fixtures. It blocks non-local browser requests and treats unexpected API endpoints or mutations as failures. No paid provider calls, real accounts, live push delivery or production changes are involved.

## Coverage

- 66 matchups across NFL, NBA and men's college basketball; search, sport/date handling, lazy detail and cached navigation.
- Empty official versus unverified schedules, stale observations, pending game detail, watchlist save/remove and reload.
- Network disconnection, 503, invalid JSON, a simulated 25-second request timeout, expired session, and matchup retry.
- Explicit pick status on card and detail: draft/unpublished picks are blocked, validated synthetic picks show exact selection, line, odds and sportsbook, schedule-only games stay pending.
- Exact matchup identity and scoped conversation history, failed chat send and retry, long responses and clear.
- Mocked owner email link request/exchange, credential fragment removal and sign-out; narrow layout, keyboard interaction, named controls, 44px icon targets, and 4.5:1 contrast for selected primary card labels.
- Research cards and game detail, including a repeat jump to the cited sportsbook after changing the chart, unavailable book history, tab keyboard navigation, source link size and enlarged findings at 320 px.
- Checked-in Chromium image baselines at phone and desktop viewport sizes. A failed run uploads actual images and pixel diffs.

The suite records load/filter/detail/cached-return wall-clock times in a JSON artifact. These are **local fixture CI guardrails**, not production service-level measurements. CI limits are deliberately looser than the target UX of 2s initial, 300ms cached/filter, and 1.5s detail. It also enforces summary-only requests and no eager matchup detail requests.

## Run locally

From `web/`, install pinned Playwright and Pillow versions listed in CI, install Chromium and WebKit, and run `npm ci && npm run build`. Start `npm run preview -- --host 127.0.0.1 --port 5173 --strictPort` in a separate terminal, then:

```sh
python tests/ui_regression.py
```

Artifacts default to `/tmp/juju-regression`. To intentionally update the image baselines, review the old/new screenshots and use the same pinned Ubuntu/browser environment with `JUJU_RECORD_VISUAL_BASELINES=1`. Commit only reviewed baseline changes; CI never records or skips missing baselines. Compare actual and expected image dimensions and pixel difference (per-channel delta >24 on >0.5% of pixels fails). Small antialiasing differences are tolerated.

## Manual release checklist (not automated certification)

- Verify real sign-in and expiry on a physical iPhone with Safari and the installed Home Screen PWA; verify keyboard/rotation/enlarged text and VoiceOver.
- Measure initial slate, sport switch, cached return and matchup detail on Railway using Wi-Fi and cellular; record p50/p95 and compare with the UX targets. Do not run any paid collection as a side effect of UI testing.
- Check schedules, matchup IDs, sources, original vs latest quotes, stale flags, and completed/postponed events against authorized live data for all three sports.
- Verify account-scoped history, logout and real opt-in notification permission/delivery in staging with isolated test users and configured push credentials.
- Complete a full accessibility/contrast audit. The automated keyboard, size, label, selected contrast and overflow checks are useful but not a full WCAG audit.
