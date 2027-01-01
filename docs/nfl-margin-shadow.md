# NFL margin research: first shadow model

V1 compares an empirical market-only distribution of integer NFL margins with
the same distribution after a regularized adjustment for opponent-adjusted
passing and protection. Integer spreads can push. Live shadow uses the median
spread from the other two tracked books as its anchor, and evaluates one exact
paired offer per game at a predeclared priority book. This is a spread-anchored
benchmark, not a direct conversion of the two books' prices. The model neither
publishes probabilities nor recommends a wager.

- `python -m backend.nfl_margin <schedule.csv> <team-*.csv>`: expanding
  prior-season fitting; closes and reconstructed prior-week stats are historical
  diagnostics, not timestamped market forecasts.
- `python -m backend.nfl_margin_shadow freeze YYYY-MM-DD --db <private-ledger> --training <schedule.csv> <team-*.csv>`:
  uses existing captured spreads only; no API calls. Persists one immutable
  versioned forecast batch, exact quotes, training fingerprint and actual
  freeze timestamp. Only same-window quotes captured 60–75 minutes before the
  listed tip qualify. A forecast frozen after that window but before tip is
  tagged late and never pooled with the on-time cohort.
- `python -m backend.nfl_margin_shadow score YYYY-MM-DD --db <private-ledger>`:
  read-only. Scores market and model against already saved finals, by matching
  the original offer exactly. Also compares conditional cover likelihood to
  the exact book’s no-vig price on decided outcomes only. Not a score-fetch job.

Before any launch: independently verify official kickoff and all feature
availability times, validate book/timestamp freshness at prediction time, run
one freeze per approved kickoff cluster, compare with same-time exact-line
no-vig and margin baselines, and quantify chronological lift and calibration
uncertainty against the market. Add lineup adjustments only when time-valid
source history and replacement impacts can be tested. Never send shadow rows,
training data or credentials to GitHub. Separate consumer research states from
trained forecast outputs.

## Kickoff-group path

The v1 kickoff-group runner is a prospective shadow test, not an app release.
It preloads historical training and same-day staged passing/protection evidence,
joins each game to the exact fixture and time in an independently saved nflverse
schedule, and makes at most one NFL US spreads request (existing budget/caching
rules still apply). Start at T−75 to T−64; quotes and forecasts must be persisted
by T−60. Staged injury prose does not enter the model. The first attempt for a
kickoff group is sticky even after a provider failure. Do not backfill a missed
window or use this schedule match as an official kickoff attestation.

`python -m backend.nfl_group_validation capture <UTC-tip> --db <private-ledger> --schedule <saved-schedule.csv> --training <history.csv> <team-*.csv> --allow-one-odds-credit`

`python -m backend.nfl_group_validation score <UTC-tip> --db <private-ledger>`
reuses the latest verified finals already in the ledger, with no API call, and
grades only original exact saved quotes. Keep results private. Test cohorts
are not enough to enable recommendations by themselves.

## Separate research signals for the next candidate

`backend.nfl_signal_packet.signal_packet` combines independently audited
evidence without changing the v1 forecast. QB scenarios require verified
starter/replacement receipts and sufficient time-valid player history; an
injury status alone cannot name a starter. Pressure profiles require an
audited charted-pressure feed and independently counted dropbacks, explicitly
separating zero charted blitzers from four-or-fewer rushers. Current free
in-season charting has no verified pressure field and must fail closed.
Market diagnostics distinguish line and payout, detect crossing or touching
NFL key numbers, track cross-book direction, and optionally compare a saved
exact offer against an observed near-close quote (not realized profit).
Every channel excludes inputs that first arrived after its evidence cutoff.
These are research modules, not live signal feeds or validated coefficients.

## Private staging fallback for the 2026 season

A live staging registration may run the same benchmark when the offline artifact
is absent. An invalid existing artifact still blocks fallback. The benchmark
uses 867 regular-season training games from 2021–25. No current-season results
are fitted. The bundle contains aggregate margin counts, fitted coefficients,
source hashes and a training digest. To reproduce it from a saved NFLverse
games.csv and five weekly stats_team CSVs in chronological season order, run

```sh
python -m backend.nfl_private games.csv stats_team_week_{2021..2025}.csv > /tmp/nfl_prior.json
cmp /tmp/nfl_prior.json backend/nfl_prior.json
```

Sources are [nflverse schedules](https://github.com/nflverse/nfldata/blob/master/data/games.csv)
and [weekly team stats](https://github.com/nflverse/nflverse-data/releases/tag/stats_team).
The schedule is a moving source. Compare the source hashes before interpreting
a difference. The checked-in digest prevents silent model replacement. The
season guard stops this fallback after the 2026 season.

The worker requires an earlier private matchup receipt, a unique event with
matching teams and kickoff, three complete current sportsbook pairs, and a
60–75 minute capture and freeze. The validation registration stores the original
offer, predictions, training identifiers and receipt references. A missing
input stays a skip. This path never writes a public recommendation.

The staging half-hour cron can wait up to 15 minutes from a normal slot when a
fresh saved NFL schedule predicts a gap. It protects known due validation and
imminent closing scans in all three leagues. The wait happens outside the worker
lock. No additional cycle is launched. Check launchedAt, dispatchWaitSeconds,
startedAt and validationStatus on scheduler receipts. Delayed starts, changed
kickoffs, credit holds and unavailable data can still prevent a forecast.
