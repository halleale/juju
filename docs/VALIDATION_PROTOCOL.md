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
