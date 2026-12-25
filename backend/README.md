# Juju research backend

Three-league FastAPI research service for NFL, NBA, and men's college basketball. The Odds API supplies timestamped spreads and scores. Official NFL/NBA reports, nflverse, and first-party college notes supply evidence. SQLite is the zero-config store; set `DATABASE_URL` for PostgreSQL.

## Start locally

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
RESEARCH_ALLOW_LOOPBACK_DEV=1 .venv/bin/python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
```

The API serves cached snapshots; app requests never trigger provider calls. The web contract lives under `/api/slate`, `/api/games/{league}/{eventId}`, `/api/ask`, `/api/feed`, `/api/learning`, `/api/bankroll`, `/api/performance`, and `/api/ops`. The API is closed by default except for `/health` and login. Use per-user login (`JUJU_OWNER_PASSWORD` + `JUJU_AUTH_SECRET`), a trusted gateway that also presents `JUJU_GATEWAY_SECRET`, or a server-side `JUJU_RESEARCH_SERVICE_TOKEN`. Never put the service token in web JavaScript or Expo. Leave `RESEARCH_ALLOW_LOOPBACK_DEV` unset outside direct localhost-only development.

Worker: `python -m backend.worker --db .data/research.sqlite --once`. Use `--collect --interval 300` on a hosted scheduler.

## Credentials and collection

Configure `ODDS_API_KEY` and `CFBD_API_KEY` securely in server environment settings. Never put them in `EXPO_PUBLIC_*` variables, source files, chat, command arguments, or the mobile bundle. Keys are absent by default; missing access does not fall back to fictional data.

Run collection explicitly from the repository root:

```sh
.venv/bin/python -m backend.cli odds --league nfl
.venv/bin/python -m backend.cli odds --league ncaaf
.venv/bin/python -m backend.cli cfbd --year 2026 --week 7
.venv/bin/python -m backend.cli nflverse --year 2026
```

CFBD currently collects regular-season FBS schedules/results plus advanced game stats for the selected week. Postseason collection, event-ID matching across providers, advanced NFL features, and verified injury feeds are subsequent work. Stored research is not automatically attached to demo recommendations. Historical values fetched today are not proof that those values were available before kickoff.

## Budget controls

Odds requests collect three featured markets in one US region, estimated at three credits per league request based on the provider's official sample. NFL plus NCAAF costs an estimated six credits for a full refresh; pricing and coverage must be confirmed for the selected plan. A single shared cache serves all users, with a five-minute collection cache. Default local caps are **450 reserved odds credits per UTC calendar month** and **30 per UTC day**, shared across both leagues. CFBD defaults to 50 requests/month and 10/day. Failed requests retain reservations conservatively because they might have consumed quota.

Override server variables only after confirming the purchased allowance: `ODDS_MONTHLY_CREDIT_LIMIT`, `ODDS_DAILY_CREDIT_LIMIT`, `CFBD_MONTHLY_REQUEST_LIMIT`, `CFBD_DAILY_REQUEST_LIMIT`. Counts persist in `.data/research.sqlite` and limits apply atomically. Use a persistent `RESEARCH_DB_PATH` in deployment; deleting the store resets local accounting. Multiple server processes must share one database. Monthly boundaries follow UTC calendar months, which may differ from provider billing cycles.

These are request limits, **not dollar billing enforcement**. Start with free/trial access; choose a paid plan only after checking its current price and commercial usage terms against the user's **under-$100/month total data budget**. Historical odds purchases, high-frequency automatic polling, and injury subscriptions are not enabled. Low quotas cannot provide continuously current quotes: stale research remains visible but is labeled stale, with recommendations disabled. There is no background provider polling.

## API

- `GET /health`: service health, recommendations disabled.
- `GET /v1/providers`: credential presence and local usage counts, never secret values.
- `GET /v1/slate?league=nfl|ncaaf`: cached normalized quotes, with provider timestamp and current/stale/expired/unavailable status. No pricing across different lines.
- Book-only timestamps retain their scope and receive `book_timestamp_only` status rather than an assertion of exact-market freshness. Ingestion time never substitutes for provider time.
- `GET /v1/research?league=ncaaf&year=2026&week=7`: stored research snapshot.

Set the mobile app's non-secret `EXPO_PUBLIC_RESEARCH_API_URL` to a reachable API base URL and restart Expo to show the separate provider research panel. An Expo tunnel exposes Metro, not this API; an iPhone cannot reach a Mac's `127.0.0.1`. Use a suitable development-network address or a secured hosted backend. The app remains usable in demo mode without this variable.

Tests: `python3 -m unittest discover -s backend/tests -v`. Mocked provider tests consume no API quota. A live nflverse schedule collection can be checked separately without a key. Odds and CFBD require their own successful live validation before claiming they work.

## Low-cost NFL spreads beta

Use the same server credential setup above, then run:

```sh
python -m backend.cli odds --league nfl --market spreads
```

This reserves one estimated Odds API credit (one US region, one market), separately caches the spreads snapshot for 60 seconds, and still respects the shared daily/monthly caps and the provider-reported balance. Collection reports the number of quotes with market, bookmaker or unknown timestamp scope without exposing credentials. A market quote can be old even when its snapshot was just received. The qualification window is two minutes in the hour before kickoff and five minutes otherwise. Book-only timestamps are never promoted to current. If the free response does not include exact-market timestamps for the required books, keep those quotes in the unverified research section and evaluate a more targeted provider endpoint before enabling alerts. See [provider docs](https://the-odds-api.com/liveapi/guides/v4/).

`GET /v1/slate?league=nfl&market=spreads` reads only the dedicated cache and never spends provider credits. There is no polling daemon, public deployment, paid service, or verified live recommendation in this increment.

### Private NFL movement briefing
Run on a single private Unix backend. Keep the Odds API key in its server
environment and the SQLite DB on a persistent private volume. Put the live app
and API behind your private network or an authenticated reverse proxy; these
development endpoints do not implement public access control.

- Run `python -m backend.cli briefing` for one safeguarded NFL spreads scan.
- For a kickoff pilot, verify the provider event ID and kickoff from the latest
  cached slate; run `python -m backend.cli briefing --event EVENT_ID --kickoff ISO_TIME_WITH_ZONE`
  at about T−75m. It examines that event for findings, using the shared NFL spread
  request (up to 27 scheduled calls before kickoff, at most one credit each
  under standard usage). It does not make up missed slots or retry failures.
  One worker at a time; don't run the older odds CLI against the same DB during the pilot.
  Existing daily/monthly caps are unchanged. Five-minute slots can produce stale
  gaps; the app labels or hides quotes instead of promising continuous coverage.
- The app GET reads the cache only, including findings. The collector compares
  the same event/book/side with distinct market timestamps, watches for moves
  of at least half a point or same-point changes of at least two percentage
  points in break-even probability, and checks the
  [official NFL injury report](https://www.nfl.com/injuries/) only for flagged games.
  If the teams/date/table don't match, no injury claim is made. Game status
  does not imply starter status, and timing does not establish a cause.
- SQLite `pregame_briefings` saves the ruleset, underlying snapshot IDs, observation
  and publication time, and each reviewed game's change/pass/insufficient state.
  Quotes live in the linked snapshots. Keep this log internal; no raw-feed
  export. Use publication as the outcome-blind cutoff. No model or pick is enabled.

**Beta acceptance.** Test one verified kickoff window. Show testers the briefing
and a plain odds board in counterbalanced order; time whether they can correctly
identify what moved, the exact current price/book, and the main uncertainty
within ten seconds. Separately, freeze comparisons before kickoff and keep
future slates untouched for an odds-only vs. evidence-enhanced evaluation when
a scoring model exists. Report coverage, uncertainty, and calibration; one
window validates the workflow, not a betting edge.

### Basketball research (manual beta)
Run `python -m backend.cli briefing --league nba` or
`python -m backend.cli briefing --league ncaab` for a shared US pregame spreads
snapshot. Both use the existing shared daily and monthly credit caps. These
are manual-only; NFL's scheduled kickoff collector is unchanged. The app
reads `/v1/slate?league=nba&market=spreads` or
`/v1/slate?league=ncaab&market=spreads` without calling the provider. Each league
has independent snapshots; the same movement rules are preliminary, and NFL
key margins and NFL injury context are not used for basketball. See the
[multisport pilot plan](../mobile/MULTISPORT_PILOT.md).

### Evidence briefing: NFL, NBA and men's college basketball

- Collect individually with `python -m backend.cli briefing --league nba --market totals`
  (or `nfl` / `ncaab`, `spreads` / `totals`). Each is separately cached and
  uses the existing shared credit caps. No new automatic jobs; the existing
  scheduled pilot stays NFL spreads only.
- **Evidence & exact prices** opens saved game analysis without making a
  provider call. It shows the same bookmaker/side over at most 40 snapshots
  from the last 72 hours, not a claimed opening line. The app only flags
  an observed holdout if two other current books previously had the same
  number, both moved at least half a point away, and the remaining quote is
  no worse on payout. Missing or stale inputs don't count as movement.
- Market probability is a margin-adjusted comparison using at least two
  other books with matched two-sided quotes at the identical half-point
  number. Compare it with the exact offer's break-even rate. Do not interpret
  it as a game model. Whole-line pushes are not modeled.
- For reviewed evidence, run `python -m backend.cli context --league nba --event ID --file VERIFIED.json`.
  The file is an array of records with `kind,url,observedAt,validThrough`. Add
  `team,player,status` for `availability`; `homeHours,awayHours` for `rest`
  (elapsed hours between scheduled starts); `site,venue` for `venue`; or
  `team,market,book,ticketsPct,handlePct,rightsVerified:true` for permissioned
  `splits`. Use real source timestamps and proper production-use rights;
  no unverified or league-wide inference. Each file replaces the active
  reviewed bundle and older bundles remain internal for review.
- Optional NFL outdoor forecast:
  `python -m backend.cli weather --league nfl --event ID --file VENUE.json`.
  Config: exact `home,away,kickoff` from the odds snapshot, verified
  `latitude,longitude,roof:outdoor|open,roofUrl`. Reads only NWS grid data
  valid at kickoff; both sustained wind and gusts plus a separate venue
  source are mandatory. A repeated check can compare saved gust forecasts.
  No weather claim is shown when the venue or forecast is unknown.
- NFL official injury checks remain available on flagged moves. NBA and NCAA
  injury/schedule notes are reviewed imports in this version, not automatic
  feeds. No commercial ratings or money-splits subscription is included.
  Exposure, schedule, availability, and splits do not quantify causation
  or imply a recommendation.

For pilot evaluation, log candidates and passes at the quote actually
observed, then compare market-only with one signal added at a time on unseen
slates. Start with NBA rest differential, NFL venue wind at totals, and NCAA
neutral site. Keep user usefulness and predictive accuracy separate. The
backend remains private; no picks or bet placement.

### Decision-card lifecycle and sportsbook handoff

A better-number finding survives an unchanged refresh when the quote and its
two peer prices are still current and retained pregame observations support the
earlier common number. The held quote must remain unchanged through the saved
snapshots; an improved or changed price must establish a fresh comparison. The
anchor is limited to the preceding 20 minutes. Never fall back to an expired
or unverified price. In cases without a timestamped anchor, show no holdout.

The odds request asks the provider for bookmaker links. Only allowlisted
HTTPS bookmaker game-page paths are accepted, with no query, redirect,
referral parameter, embedded credentials, or bet-slip route. Otherwise
the app offers a clearly labeled official sportsbook homepage instead of
claiming an exact game link. Juju does not add wagers to slips, place bets,
or verify the offer after leaving Juju.

### Official NBA status and the research case
The NBA manual briefing collector also checks the latest linked
[official NBA injury report](https://www.nba.com/players/injury-report), or
refresh it separately with `python -m backend.cli nba-report`.
Install Poppler's `pdftotext` in the private backend runtime. It ingests only
official report links, checks link and PDF timestamps, caches the report for
10 minutes, and attaches recent rows only to a matching ordered matchup and
local tip. An unlisted player or a report without a match stays unknown. This
check spends no Odds API credits and doesn't change the pinned NFL pilot.

The evidence drawer leads with the case for an exact side, the strongest
price/coverage limitation, and any matching opposite-side offer. Each angle
distinguishes sourced, unverified or not applicable and links available source
records. Exact-number market estimates remain market comparisons, not a
calibrated win forecast. Context confidence gives partial credit for the
verified relevant categories rather than treating one note as complete research.

### NFL spread research (offline only)

Run `python -m backend.spread_replay /path/to/games.csv` with the [nflverse schedule archive](https://github.com/nflverse/nfldata/blob/master/data/games.csv). The report compares the margin-adjusted closing market to a simple challenger that adds recent score margins and rest. It ignores whole-point lines, rejects bad price pairs, and uses prior scores only. The 2022–2025 holdout is separate from training; metrics are lower-is-better.

First run: 617 held-out games. The challenger underperformed the closing market (Brier 0.25017 vs 0.24950; log loss 0.69348 vs 0.69215) and remains offline. Archive SHA-256: `088c89615544391e4f17a9904979f0f731fcdcc06697c17d8c6dd1239815b32c`. These were archived prices, not verified earlier quotes. Injury, weather and other news were not scored as predictive features. A future production forecast needs point-in-time evaluation against the market available at the decision, plus calibration and live shadow testing on unseen games. Better-number observations are not recommendations.

### Reconstruct a historical decision (private research)

`python -m backend.research_cut --db /path/to/research.sqlite --event EVENT_ID --at 2026-12-09T03:00:00Z --league nba --market spreads`
reads saved NFL, NBA or men’s college basketball spread/total research without calling providers, spending credits or writing to the database. It excludes quotes not verifiably fresh at the cutoff and evidence ingested later, even if the evidence's payload uses an earlier timestamp. A benchmark requires at least two other books' fresh, paired odds at the identical half-point line. No published predictions, opening or closing-line inference, or historical paid backfill. Old snapshots can have no benchmark; do not fill gaps. Keep raw exports internal unless data rights are verified.

NBA replay includes an official report only if Juju had stored it by the cutoff. It records which teams actually have listed players; neither absent teams nor unlisted players imply healthy or available. Curated SEC availability links are allowed in reviewed college evidence imports; no automatic SEC feed is claimed.

### Private three-league live feed pilot

With the server-only Odds API key configured and the intended research database selected,
run `python -m backend.live_pilot`. It verifies the remaining credits with a free request,
then runs one pregame spread scan per league (NFL, NBA and men's college basketball);
maximum three normal odds credits, no retries or background schedule. It optionally reads
the official NBA injury report; retrieval does not imply availability coverage for every matchup.
Preserve the run summary separately from provider credentials.

Use `python -m backend.pilot_report --db PATH --report RUN.json --output report.html`
to create a small private, clearly dated record with at most one example per league.
Do not commit the output or the private database. The recorded report does not refresh
or place bets. The Expo app's continuous-data mode still needs an authenticated deployment
of the read API before using real data on a phone outside the development environment.

### Private saved-spreads phone beta

Set RESEARCH_DB_PATH and run python -m backend.phone_today --out FILE for the
offline view. It shows verified spreads as of each league's capture and charts
real same-book, same-side observations. Page refreshes do not spend odds credits.
Unavailable injury or weather evidence stays unverified.

To refresh the underlying snapshot, use python -m backend.phone_refresh --slot
YYYY-MM-DD-label --out FILE with the existing protected odds credential and
database. The job has no retries and produces a replacement only if all three
leagues have a new usable capture. Each dated slot can run once. Publish the
generated page only to the owner-private preview. Never commit the database,
generated report, or credentials to the application repo. This is periodic
saved data, not a continuous feed or a live recommendation system.
