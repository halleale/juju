# Juju | Agent briefing prototype

An NFL agent briefing in React Native / Expo. The home screen leads with decisions, not an odds board. Replay three fictional snapshots, choose which books to check, inspect exact-line evidence and add or remove a conditional watch. A better price does not trigger a watch if the evidence invalidates the underlying decision.

## Try the replay

1. On the briefing, watch Detroit -2.5.
2. Run the next scan. The sample meets the target and records an in-app update.
3. Run one more scan. The sample price improves, but changed injury evidence pauses the watch.
4. In Preferences, try FanDuel alone. Different point spreads do not count as comparable prices.

No network, background updates, model, push notifications, betting, account connection or actual odds. Preferences and watches reset on reload. The three displayed sportsbook names identify simulated examples only.

## Run from source

Use Node.js 24. Run `npm ci` then `npm run web` for the browser, or `npm start` for Expo Go with a matching SDK. Run `npm test` and `npm run typecheck` to verify. `BUILD_BRIEF.md` tracks the product milestones.

## Value screen

This version ranks simulated pregame candidates by market-implied expected return at the actual price shown. It does not confuse a better price with a validated probability forecast. Open **View evidence** to see the break-even probability, adjusted market estimate, reference quotes, disagreement range, and strongest caveat. See [Value research and launch gates](VALUE_RESEARCH.md).

The research case demonstrates an evidence order: line movement and injuries drive the replay decision; splits, weather and historical analogues add context and carry explicit limitations. Each simulated observation displays its source and time. No external research feeds or learning jobs are connected.

## Live research (NFL pregame spreads only)

Start the existing FastAPI service with a server-side key and make one guarded collection as described in [backend setup](../backend/README.md). Set `EXPO_PUBLIC_RESEARCH_API_URL` to the service's non-secret origin before starting Expo. On an iPhone this needs a reachable private development server; never embed the provider key in the app. Without a backend origin, Live research explains the gap and Demo replay remains explicitly separate.

Current rows require an exact-market timestamp. Older and book-level-only rows are separate and collapsed by default, nothing is shown if a request fails, and prices are grouped by game, side, and number. No live edge, notification, pick, injury, or weather claim is enabled by this integration.
