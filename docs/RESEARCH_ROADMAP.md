# Juju research beta: reliability and validation

## Product contract

Juju shows saved market observations, matchup evidence, missing data and an auditable record. It does not publish predictions or a suggested stake until independently validated. A sportsbook's margin-adjusted probability is a market benchmark, not a calibrated model. Quotes at different lines cannot be compared using the same probability; whole-point quotes have push risk.

The consumer views are Today (saved schedule and brief availability), Updates, Ask and Track record. Provider collection controls and quota are under Data and research settings. Reloading the view only reads saved data. Original quotes are retained; reevaluations are separately timestamped.

## Validation work

- [x] Regression tests for NBA matchup/date/time identity, change/reversal deduplication, durable scheduled markers, source-backed excerpts, retrieved web source URLs, and same-number benchmarks.
- [x] Exact-offer paired Brier score for shadow forecasts vs no-vig market; exclude pushes, sample rows, missing values, mismatched offers and duplicate decisions. These diagnostics are not a validation result.
- [x] Keep both model publication and promotion blocked. The existing champion/challenger rules are retrospective filter comparisons, not an independent model experiment.
- [ ] Verify provider freshness, identity and quota behavior using a private deployment; inspect failures, sample separation, collection receipts, and concurrent-worker behavior. Never treat an expired report or missing data as available.
- [ ] Build an event-grouped, point-in-time dataset from archived decision quotes, source receipts and independently verified finals. Record feature timestamps, model version and training cutoff. Exclude late-arriving inputs and any reused evaluation data.
- [ ] Establish a prospective holdout per league with a predefined sample-size calculation and frozen evaluation protocol. Compare both candidate and baseline on the same events, lines, sides, books and decision times. Preserve every forecast and abstention, including failures.
- [ ] Evaluate model vs market Brier/log loss, calibration by probability band, sample coverage and uncertainty with event-level resampling. Analyze whole-point push probabilities separately rather than treating them as losses.
- [ ] Validate statistical performance, operational reliability and source accuracy before changing the publication gate. Require independent review of any model promotion; never enable it based on a backfilled filter comparison.
- [ ] Validate the mobile web flow with representative real data and test whether users can correctly identify the matchup, latest saved quote, and key uncertainty within 10 seconds. Add approved team-logo assets where rights and stable identifiers are established.
- [ ] Assess repeat usage and provider/LLM costs before native mobile or new leagues.

## Scope and follow-ups

The current pass is a conservative, testable increment. Source-URL provenance and exact excerpt matching do not independently verify the truth of a source; live AI synthesis is labeled as such. Alert state prevents repeat processing by a serial worker; multi-process atomic idempotency and failed-job recovery require dedicated deployment tests. The historical closing-line score is diagnostic, not realized return. No data subscriptions, new paid calls, public publication or deployment are included.

## Cutoff cohort v1 (second implementation pass)

- Worker registers one prospective record per real, known matchup on the first cycle reached in the T-75 to T-60 minute window. A missing current quote/model is recorded as an abstention, not filled in later. A known upcoming matchup first reached after the window is marked missed. Earlier research briefs remain unchanged.
- Forecasts require the exact saved quote pair, actual cutoff time, and point-in-time model inputs. New registrations are separate from historical diagnostics; their outcomes are joined only to identity-matched postgame provider finals.
- Track record displays registered games, forecasts, abstentions (with reasons), pending grades and pushes, plus paired conditional Brier and log loss **by model version**. Scores exclude pushes; the cohort only covers games observed by the worker before kickoff. The report does not claim all scheduled games were observed or that outcomes are independent across games.
- Cross-host PostgreSQL advisory locks and local SQLite file locks serialize the entire worker cycle; a busy cycle does not overwrite operational health or initiate new provider calls. A partial scan may resume unprocessed games. Recovery after a crash between multiple append-only writes remains to be tested.
- Web research cache now checks the full matchup identity and provenance; cached current research does not consume the six-game refresh batch. Failed research observes a short retry cooldown; samples never trigger AI research.
- Remaining: verified and sufficiently deep history and context, real production-provider receipts, independent holdout protocol with sample-size calculation and uncertainty, and model approval. The NFL model artifact and verified basketball site/history are inputs, not fabricated defaults. No recommendations or automated promotion were enabled.

## Coverage and model evidence pass

See [VALIDATION_PROTOCOL.md](VALIDATION_PROTOCOL.md). Saved-data tracking now captures observed schedule-only fixtures and missed windows independently of whether the worker can forecast. The provider schedule is not an official complete denominator. As-of historical basketball results aggregate verified archived receipts, NFL dated artifacts require prior-season training and exact source capture, and the track record includes paired improvement, exploratory slate-day uncertainty, calibration and push diagnostics. Provider holds do not block saved-data validation. Routine scheduled checks do not trigger the operator webhook unless the stance changed; repeated ops notifications are throttled. No production activation, new subscription, public pick, stake, or model promotion is included.

## Continuous learning: same-offer model experiments

Frozen shadow alternatives now test the basketball team-only/market-only
structures and NFL passing/pressure removals, with comparable exact-offer
scores, model identity and pilot-size planning. The main model remains
research-only. The Track record reports exploratory evidence and data
integrity exclusions; no outcome-based refits, retroactive alternatives,
model promotion or paid acquisition were enabled. Next: accumulate actual
pilot data, agree on effect/coverage targets, lock an independent future
cohort, and verify final results against a trusted second source.

## Point-in-time feature collection

Cutoff registrations now freeze source-backed availability, efficiency,
observed turnaround and exact market context, with explicit missing or
partial values. Graded market-only observations remain separate from model
scores and provide additional prospective outcome labels. A private
saved-data export and coverage summary support future experiments without
backfilling or changing weights. Next: observe real provider coverage,
establish independently verified results, complete structured college
availability, rating/minutes collectors and schedule/travel sources, then
test new inputs on a predeclared independent cohort. No new paid collection,
training, recommendations or deployment are included in this pass.
