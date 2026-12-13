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
