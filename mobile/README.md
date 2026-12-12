# Juju | Agent briefing prototype

An NFL agent briefing in React Native / Expo. The home screen leads with decisions, not an odds board. Replay three fictional snapshots, choose which books to check, inspect exact-line evidence and add or remove a conditional watch. A better price does not trigger a watch if the evidence invalidates the underlying decision.

## Try the replay

1. On the briefing, watch Detroit -2.5.
2. Run the next scan. The sample meets the target and records an in-app update.
3. Run one more scan. The sample price improves, but changed injury evidence pauses the watch.
4. In Preferences, try FanDuel alone. Different point spreads do not count as comparable prices.

The replay uses no network, background updates, model, push notifications, real odds, wagering, or accounts. Preferences and replay watches reset on reload.

## Run from source

Use Node.js 24. Run `npm ci` then `npm run web` for the browser, or `npm start` for Expo Go with a matching SDK. Run `npm test` and `npm run typecheck` to verify. `BUILD_BRIEF.md` tracks the product milestones.

## Value screen

This version ranks simulated pregame candidates by market-implied expected return at the actual price shown. It does not confuse a better price with a validated probability forecast. Open **View evidence** to see the break-even probability, adjusted market estimate, reference quotes, disagreement range, and strongest caveat. See [Value research and launch gates](VALUE_RESEARCH.md).

The research case demonstrates an evidence order: line movement and injuries drive the replay decision; splits, weather and historical analogues add context and carry explicit limitations. Each simulated observation displays its source and time. This replay uses sample data and does not train a model.

## Live research (pregame spreads)

Start the existing FastAPI service with a server-side key and run the guarded briefing collector as described in [backend setup](../backend/README.md). Set `EXPO_PUBLIC_RESEARCH_API_URL` to the service's non-secret origin before starting Expo. Live research on an iPhone requires a private gateway that authenticates the tester and connects to the backend server-side. The local development exception is loopback-only; do not embed provider or service keys in the app. The Expo client does not yet implement public per-user authentication. Without a backend origin, Live research explains the gap and Demo replay remains explicitly separate.

One card per matchup leads with a verified move when available, the exact number and price, and official NFL game status if the report matches. Evidence expands to show both timestamps and the exact offers by side and spread. Quotes without fresh market timestamps are hidden by default. The live screen refreshes the existing snapshot while open, not the provider. Live research never falls back to demo data. Switch to the sample replay in Preferences. No live picks, validated edge, weather, or notifications are enabled.

Use the league selector to switch between NFL, NBA, and men's college
basketball. Basketball uses manual pregame spread snapshots, without the NFL's
injury summaries or key-margin callouts. See [the rollout and research plan](MULTISPORT_PILOT.md).

NFL, NBA and men's college basketball each have separate **Spreads** and **Totals**
views. Open **Evidence & exact prices** to see timestamped saved observations
when available, an exact-number benchmark, and sourced situational context.
Gaps are shown explicitly. Totals are collected manually in the private beta.

### Decision cards and watches
A current research finding shows its exact offer, matching market observation,
sourced context when available, and a recheck condition. The **evidence
confidence** score uses three visible components: quote recency (35 points),
market confirmation (40), and verified situational context (25). It is an
editorial evidence-quality rubric, not win probability, expected return,
causality, or a validated model.

League, market, books, and up to 30 exact-line watches persist on this device
using AsyncStorage. A watch verifies the same event, side, line, book and a
price at least as good as the target. It reads cached data only while visible;
it never triggers provider scans, push alerts, or bets. Sportsbook links
either open the allowlisted provider game page or explicitly label the
official sportsbook homepage as the fallback. Always recheck price at the book.

The shared matchup component has visible team names, optional club marks, and
initials for unavailable or unconfigured marks. Team-logo assets are not shipped
in this source repository. Only point `EXPO_PUBLIC_TEAM_MARKS_ORIGIN` to an
approved HTTPS asset host when the rights to use the marks have been verified.
The owner-only phone demo uses a separate six-team artwork pack.

Each matchup starts with **Juju’s call**: Worth a look (a verified better number
at no worse a price), Watch only (a move without a verified better offer),
Pass for now, or No current call. A flagged offer shows side, line, book, price,
the two comparison books, and when the comparison no longer applies. This is
observed line-shopping evidence, not a win prediction or a validated edge.
