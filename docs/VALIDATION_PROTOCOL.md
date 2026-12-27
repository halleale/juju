# Juju validation and launch gates

This is an operating proposal, not proof of model quality or authorization to enable collection. The existing publication and model-promotion gates remain closed.

## 1. Coverage before forecasting

- Use independently verified official schedules when available. The provider events API is a useful listing, **not** proof of league-wide completeness. Preserve its source, observation time and exact matchup identity.
- Record every real fixture observed by the worker before kickoff, regardless of whether odds, player news or a model exist. Register the first T−75 to T−60 minute opportunity with an exact quote or an explicit abstention. Record a missed-window abstention if the worker reaches a known fixture after T−60 but before kickoff. Never backfill a prediction after kickoff.
- Compare registered fixtures against the pregame-observed denominator, separately tracking late discoveries and identity conflicts. This measures our worker, not 99% official schedule coverage. Reconcile against a complete official slate before claiming an official coverage percentage.
- Initial operational objectives: 100% exact identity on the manually audited sample, at least 99% official fixture coverage **once a complete official denominator exists**, no contradictory or stale quote offered as current, and no untraceable published claim. Measure actual performance before calling these objectives met.

## 2. Reproducible source inputs

- For basketball, combine multiple archived finals receipts as of the odds capture. Count a game once; exclude conflicting equal-timestamp finals, conflicting identities, missing venue proof, records first saved after cutoff, and samples. A later correction can be used only if actually known by cutoff. Preserve the history digest, receipt references and cutoff. The rolling margin baseline does not invent player impact or neutral site. Historical inputs are limited to the stored receipt window; a true full historical feed still needs to be connected.
- For NFL, the existing dated offline training artifact must have a prior-season training cutoff, at least the model's declared training minimum, a training hash, exact captured quote pair and an on-time source capture. The live worker does not fabricate an artifact, substitute a later forecast, or obtain new training data by itself.
- Audit source identity and feature timestamps. A source URL is provenance, not independent proof of claim truth. Store sourced data as immutable inputs and log unavailable factors.

## 3. Prospective model evaluation

Use separate cohorts per league and immutable model version. The initial prospective records are diagnostic, not a confirmatory holdout.

Before a confirmatory cohort starts:
1. Choose one candidate, freeze its version, feature/data definitions, eligible sports/markets, decision time, and default abstention rules. Freeze this plan before seeing outcomes; model changes create a new cohort.
2. Define the primary metric: paired Brier improvement (same exact spread, book, quote timestamp, side; model conditional cover probability vs no-vig market conditional cover probability). Positive improvement means lower error. Log loss, calibration by band, forecast coverage, missing/pending finals and pushes are secondary diagnostics. Model push probability is assessed separately; no market push probability is invented.
3. Agree on the smallest practically meaningful improvement with the owner before estimating sample size. Use a historical/pilot period not reused in the confirmatory test to estimate variation in paired losses, including correlated games on the same slate day. Use resampling or simulation of complete slate-day blocks to plan the sample needed for 80% power at a prespecified two-sided 5% error rate. Define a fixed end date or required count of unique graded games and slate days; abstentions and missing grades stay visible. Do not repeatedly test and stop early when favorable.
4. Evaluate the frozen candidate once at the agreed end. Require paired improvement with uncertainty consistent with the predeclared criterion, acceptable probability calibration, sufficient coverage, data/source integrity, and budget/operational safeguards. Compare separately by league. If inconclusive, hold the model and investigate; do not promote based on a favorable subset. A good predictive metric does not establish profitability.

The current UI shows **exploratory** 95% intervals from deterministic resampling of complete ET slate dates when at least ten dates are available, plus model/market scores, calibration bins and push diagnostics. Ten dates is an exploratory display floor, not a statistically justified release threshold. Shared-team and cross-date correlations may remain. A formal sample size, locked holdout and independent review are still required.

## 4. Production gates and notifications

Use the standalone staging checklist in STANDALONE.md: verified restore, readiness, owner login, no client provider secrets, old collector reconciliation, actual quota/AI receipts, and one worker. Keep paid paths held until explicitly authorized and all conditions pass. No new paid provider requests are required for the coverage or validation ledger; existing saved-data validation continues when collection is held.

Only configured notifications use the existing operator webhook. Material changes carry their event identity; routine scheduled checks without a changed stance stay in the feed. Persistent notification attempts suppress repeated operational alerts for one hour and repeated attempts for the same material event. Attempts are not delivery guarantees. User-facing push notifications/watchlists and verified native device testing are separate follow-ups.

## 5. Model input experiments

At the actual pregame cutoff the worker freezes the full forecast and, when
all inputs are available, a small fixed family of alternatives. Basketball
compares its market-anchored team-rating model with team ratings alone and
with the structural market-margin distribution alone. The latter is **not**
the sportsbook's exact no-vig price; that price remains a separate benchmark.
NFL's offline artifact freezes the full forecast, a forecast without the
passing adjustment, and a forecast without the pressure adjustment. The
remaining input and fixed adjustment cap are unchanged; the model is not
refit. Older NFL artifacts lacking a current code/training fingerprint are
legacy diagnostics, not new model experiments.

All alternatives are scored on the identical pregame side, exact spread,
book, price, timestamp and outcome. They compare conditional cover
probabilities on non-push games, using the same graded rows for primary,
alternative and sportsbook scores. Pushes remain separate diagnostics.
The freeze contains a digest of the comparison and a fingerprint over model
version, model/input/validation source code, and (for NFL) the training hash.
Changing the fingerprint starts a distinct diagnostic group; there is no
merging of old versions or computation of new alternatives after kickoff.
The report rejects duplicate registrations, duplicate grade receipts,
missing referenced final receipts, mismatched scores or quote identity,
and results inconsistent with exact settlement arithmetic. The original
provider result receipt is retained; independent official result
reconciliation and handling subsequent corrections still need verification.

The Track record page shows matched games, slate days, paired Brier scores
and exploratory date-block intervals. An alternative scoring better than the
main model in these data is a lead to investigate, not causal proof of an
input's value or authorization to promote it. Small samples, multiple
alternatives and correlated games require caution. No model is retrained,
selected or promoted automatically.

For planning a future independent test, choose a minimum meaningful
paired Brier improvement *before* starting the test, then run the
saved-data-only pilot sizing command, for example with a value chosen by
the owner:

```sh
python -m backend.plan_validation --league nba --pilot-days 28 --minimum-improvement <owner-agreed-Brier-delta>
```

This provides a rough normal-approximation sample estimate using variation
of the per-slate-day paired loss sums centered for games per slate. It
requires at least ten distinct pilot slate days and nonzero estimated
variation; it returns no estimate when these conditions are not met.
The 80% power and two-sided 5% error assumptions are planning parameters,
not demonstrated power. Check provider/fixture coverage, possible cross-date
dependence, missing grades and multiple comparisons; agree on a fixed
future test period and target count with an independent reviewer. The command
does not start a holdout, impose a meaningful-effect target or approve a model.

## Pregame feature packets (research only)

A new registration within the T-75 to T-60 window freezes a versioned,
digested feature packet. When a saved current spread exists, the packet's
as-of time is the actual quote receipt, not the later worker time. Otherwise
it records the worker's actual registration time and missing market data.
Records reached after the window are not backfilled. The packet preserves
per-factor available/partial/unavailable states and actual saved source IDs,
observation times and ingestion times. The coverage report counts these
states separately from forecast coverage. No packet changes model inputs,
weights, recommendations, or publication gates.

- **Availability.** NBA: exact official pregame schedule and report identity,
  report URL timestamp, freshness and only explicitly listed player
  statuses. Optional supplied minutes snapshots are matched by exact team
  and player name; missing players, conflicting statuses and missing minutes
  are not imputed. NFL: recent saved, officially sourced flagged player rows,
  not a complete roster. College player availability is unavailable until a
  structured source is established.
- **Efficiency.** The existing NFL historical matchup features require
  a timely matching nflverse source receipt. Supplied NBA net ratings/pace
  and college adjusted efficiency/pace snapshots require exact team names,
  source URL and observation/receipt times no more than seven days old.
  These supplied sources are not independently confirmed. No new collector
  or opponent-adjustment methodology is included.
- **Rest.** Only previously observed completed games are eligible. Hours
  between scheduled starts and short-turnaround flags (144 hours NFL,
  30 hours basketball) are exploratory proxies, not verified actual rest
  or travel; incomplete schedule coverage is explicit.
- **Market.** Freeze an exact current two-sided spread at the evaluated
  book, or a deterministic reference book when the model abstains. An
  earlier saved quote must be fresh at its own capture, 5 minutes to 6
  hours earlier at the same book. Spread change and same-line price
  change are distinct; a moved spread has no comparable implied price.
  Other books enter the packet only when their line matches exactly.

A game with a valid frozen two-sided quote but no model forecast can receive
a separate exact home-side market outcome label. It contributes neither to
model forecast counts nor model scores. The exploratory earlier-price vs
cutoff-price benchmark uses only matched book/side/line non-push outcomes.
The private, saved-data-only CLI can export exact graded rows:

```sh
python -m backend.export_features --league nba --days 28 --db /path/to/private.sqlite
```

The API report contains aggregate feature coverage, not player-level feature
rows. The export includes precise timestamps, source receipt IDs, feature
packet digest, model version/fingerprint (if present), exact quote and final
receipt ID. This is not a training-ready dataset or a recommendation feed:
source coverage, corrections, independent outcome verification, temporal
splits and independent evaluation still need review. The changed validation
code also changes the model-code fingerprint; do not combine fingerprints
or use old NFL artifacts as fresh experiment evidence.
