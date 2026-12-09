# Juju multisport pilot

## Release order

1. Keep the existing one-game NFL test on its pinned checkout. Separately, enable manual NBA and men's college basketball spread collection behind the private research API. No alert, pick, betting flow, paid feed, or continuous collection is enabled by this change.
2. Add NBA official player status, then scheduled rest and travel. Show the exact report time and which offer was observed before/after the update; if the sequence is ambiguous, don't label it an injury-driven move.
3. Add NFL stadium wind/gusts and roof status. Treat it as context on spreads; run the stronger weather hypothesis on totals later in shadow mode. Use an opponent-adjusted team rating as a baseline, not another pick generator.
4. Keep men's college basketball opt-in for curated slates. Test pregame ratings only after verifying the data license, team-ID joins, and historical snapshot coverage.

## Small experiments, not more dashboards

| Sport | Evidence to start with | What to compare |
| --- | --- | --- |
| NBA | Official status transitions for players with large expected roles; role measured with lagged minutes/usage and lineup overlap. Next: back-to-back, rest differential, travel and time-zone shifts from the schedule. | Same line and price before/after the report, across independent books. Can Juju save checking time and spot offers that remain out of sync? |
| NFL | Lagged opponent-adjusted EPA/play and success rate, separate offense/defense and QB context. For outdoor/open-roof games use projected sustained wind and gusts, not temperature alone. | Market-only vs. market + team context. Predeclare weather comparisons; report sample sizes and uncertainty. Ignore unverified roof and don't rely on tiny historical ATS splits. |
| Men's college | Pregame adjusted offense/defense and tempo; neutral-court flag, travel/rest and major lineup updates where coverage is reliable. KenPom as an external benchmark only after authorized usage is confirmed. | Market-only vs. market + ratings; test neutral/tournament games separately. No assumed injury coverage, no use of end-of-season ratings as historical inputs. |

Sources to validate: [NBA injury reports](https://www.nba.com/players/injury-report), [nflverse play-by-play](https://github.com/nflverse/nflfastR), [NWS forecast API](https://www.weather.gov/documentation/services-web-api), [KenPom API](https://kenpom.com/register-api.php) and its API-specific terms. Publicly visible rankings do not establish production reuse rights. Save observation and source timestamps and provenance for every displayed claim.

## Cost and rollout

- The Odds API: one US-regions spreads snapshot for one league normally costs one credit, independent of games returned. Use one collector, one database, no app-triggered provider calls. NBA and college are manual only. Reserve NFL pilot headroom first; skip basketball on heavy scan days. Example for planning: two NBA snapshots on 20 days plus two college snapshots on eight selected dates = 56 extra credits total. Keep existing 30/day, 450/month shared safeguards untouched. See [provider quota docs](https://the-odds-api.com/liveapi/guides/v4/).
- Start with a password-protected mobile web beta once a private host is ready, not an app-store rollout. Require a private network or authentication for the API and app, HTTPS, permission to show each feed, retained SQLite/log storage, a working kill switch for the collector, and no public raw feed or client-side keys.
- Product gate: 5–10 testers should be able to identify what changed, where the exact offer was last observed, and what's uncertain in 10 seconds compared with a plain odds board. Measure stale coverage and false alerts before enabling opt-in watches.
- Model gate: timestamp every candidate and pass before kickoff, use a frozen market-only baseline, and add one signal at a time to test incremental value on untouched future slates. Track probability calibration and closing-line value separately from realized return, with sample sizes and uncertainty. A few wins or a few favorable closes are not validation.
