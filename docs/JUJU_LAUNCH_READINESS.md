# Juju release review · December 12, 2026

**Decision: keep the current build owner-only and research-only.** It can
verify and display research; it cannot yet reliably suggest what to bet.

| Gate | Verified now | What must be true before release |
| --- | --- | --- |
| User journey | The phone preview's college cards lead with the verdict, exact saved spread and price, cited reasons, and what could change the read. It correctly separated 2 sourced write-ups from 67 market-only games. | Keep demo clearly separate; give users a useful ranked brief rather than a wall of market-only games. Test repeated use across multiple slates, including thin and conflicting evidence. |
| Forecasting | The simpler and nonlinear NFL passing/rest candidates lost to the no-vig baseline. The nonlinear test reused 616 held-out closing half-point spreads; there is no qualified NBA or college model. | Validate each league/market separately at a fixed decision time. Show calibrated cover/push/loss probabilities at an exact quote only after qualification. Pass if edge is too small after price and uncertainty. |
| Native build | There are two Expo entry points: root `src/App.tsx` starts with sample picks; `mobile/` has a research client and a separate demo. The private preview is generated HTML, not a native release build. | Pick one canonical app, route it to the same research contract, keep demo out of the default path, and verify a signed build on device. No TestFlight release is claimed. |
| Access and storage | Added a fail-closed gate to staging API routes. The API smoke test rejected anonymous requests and served archived data only to an authenticated caller. The phone preview is separate. | Per-user sign-in at a trusted gateway; no shared credential in Expo. Managed durable storage, access logging, backup/restore, a rollback drill, monitored failures, and no quote reclassification from saved to live. |
| Operation | A manual bounded worker can freeze and grade exact saved offers; it does not depend on the model or the preview. A fixed input can be replayed without spending provider credits. | Run a hosted three-league scheduler with budget ceilings, input freshness, end-to-end receipts, alerts for feed/source failure, and a proven rollback. A feed outage must not appear as no games or no edge. |
| Distribution | Research-only, no wager placement. Public GitHub is code only; private ledgers stay outside the repo. | Confirm provider display/storage rights, privacy and age/responsible-use design, and obtain a platform/legal review before sportsbook links or public distribution. [Apple's guidelines](https://developer.apple.com/app-store/review/guidelines/#gaming-gambling-and-lotteries) are not a determination of Juju's classification. |

## What a qualified card ranks

Show both **cover likelihood** and **value at the price**. The matchup
projection estimates the chance to cover the exact handicap. Recommendation
requires the price to leave a credible edge after uncertainty. Illustration:
a hypothetical 57% cover estimate at −150 is worse value than a 55%
estimate at −110, assuming no push. Neither is a model output or a live
recommendation. Never sort by payout as a substitute for this comparison.

## Fastest path to a trustworthy first recommendation

1. **Capture and replay college spreads first, keep NFL and NBA in the
   research experience.** Start with a single decision cutoff and a paired,
   same-book offer with timestamps. Join only pre-cutoff efficiency, pace
   and neutral-site inputs. [CBBD historical daily
   ratings](https://api.collegebasketballdata.com/data-availability) are a
   candidate input; earlier seasons are on Tier 3. Its [lines
   schema](https://api.collegebasketballdata.com/api/lines) does not list an
   observation timestamp for each price, so do not substitute it for a
   verified offer at the selected cutoff. [The Odds API historical
   snapshots](https://the-odds-api.com/historical-odds-data/) or Juju's own
   collection can supply timestamped quotes. No subscriptions purchased
   or historical credits spent in this review.
2. **Run a blind comparison.** Use expanding chronological folds, exact
   identical offers, and a fixed feature recipe. Compare no-vig market,
   regularized matchup-only, and market-plus-matchup. Record coverage,
   calibration, log loss and Brier, and use a date-block uncertainty
   estimate. Assess push probability on whole-point lines separately.
   Close price is a diagnostic, not a feature for an earlier decision.
3. **Earn the right to show picks.** Freeze the model version, book, line,
   price and rationale before tip. Run unpublished predictions across
   multiple fresh slates. Do not expose a pick or lean until independent
   evaluation supports the league/market and the current offer clears a
   conservative threshold. The app explains verified drivers and the
   countercase; an LLM may summarize those inputs, never invent a price,
   injury, edge, or percentage.
4. **Open an authenticated beta, not a public launch.** Prove sustained
   coverage, failure recovery, original-line grading and quality on an
   actual mobile build before widening access. Leave wagering and
   sportsbook handoff out of this release path.

### College offer admission

The read-only `python -m backend.college_offer_replay LEDGER.sqlite` check
evaluates the saved college archive with a fixed 60-minute pretip decision
cutoff and a 15-minute collection window. Each side must carry a fresh,
market-level update at capture, and both sides must be mirrored at one
book. Conflicting event identity or same-timestamp odds are excluded.
The report outputs counts, not raw offers. Its market baseline is a
conditional no-push probability; pushes still need separate evaluation.
The cutoff currently uses the feed's tip and must be independently
matched to official game time before training or comparing models.
This input audit is not a cover model and does not turn on picks.

### Sunday NFL shadow test

One live spreads scan captured 13 Sunday fixtures. The official injury
report initially missed Rams–49ers because the team-link parser excluded
digits. After the fix, the replay attached listed player statuses to all
13 fixtures and both teams in 12. An unmatched or empty report still
never declares a roster healthy. The preview now puts the exact saved
spread and quote time ahead of research, distinguishes a QB watch from
an evaluated pick, and separates official context from no model output.

Added an offline rushing-efficiency challenger on the same 616 NFL
closing half-point games. Adding prior-game, opponent-adjusted rushing
EPA improved mean log loss by only 0.000081 over market-only; the paired
week-block interval [−0.000180, +0.000341] crosses zero. The version
combining rushing, passing and rest was worse than market-only. No
2026 picks or probabilities come from this analysis. Next falsifiable
test: timestamped confirmed QB and offensive-line availability compared
to no-vig same-book offers on a genuinely new holdout.

The private `backend.nfl_shadow` runner takes a single dated capture and
a separate results pass. It saves original offers, excludes incomplete
pairs from the shadow cohort, identifies which games met the fixed
cutoff, and grades exact quotes including pushes. It never rewrites a
quote to fit later data. Settlement checks plumbing, not predictiveness.

### Add research inputs without turning them into picks

The NFL card displays shrinkage-based opponent-adjusted passing EPA per
dropback on both sides, with sample sizes and descriptive sacks taken and
generated. The test matched all 13 Dec 13 fixtures to kickoff/team IDs.
It used only completed prior weeks (current week expressly excluded,
even if that week's Thursday game had a result), and only an upstream
team-stat snapshot timestamped before kickoff. The card visibly marks
these as context, not inputs producing a published cover probability.
Protection comparisons do not claim to isolate the offensive line or
estimate pressure. Pregame starter / offensive-line changes are a
separate, still-unvalidated scenario feature, not implied by team averages.

Source collection can be broad. Keep a family out of recommendations
until adding it improves the frozen price-only baseline on new slates.
Prioritize confirmed QB/OL roles and opponent-matchup splits for NFL
spreads, roof/wind for NFL totals, replacement minutes for NBA, and
adjusted efficiency/pace/neutral site for men's college basketball.
Record lineup data and market changes at their own timestamps to reduce
hindsight and double-counting. Use professional research to explain the
matchup; don't invent an effect size for one player or one report.

### Autonomous Sunday research lap

`python -m backend.nfl_shadow research YYYY-MM-DD --db LEDGER.sqlite`
runs without odds or OpenAI credentials. It reads one saved NFL spread
scan, uses NFL.com for availability, fetches the two fixed nflverse CSV
sources itself, verifies the upstream stats time and matchup, and saves
per-game observed evidence and the next unresolved research question.
The `capture` phase runs the same research after its bounded odds fetch.
The `grade` phase stakes no wagers and still grades exact original prices.
A stats-source failure leaves the market quote and other evidence intact;
it does not silently substitute a previous or future snapshot.

The real Dec 13 replay checked 13 fixtures, attached verified team stats
to 13, and flagged two quarterback follow-ups without altering one saved
price. This is an agent choosing what to check, not yet resolving every
question or producing a qualified cover probability. Next: verify active
and starting roles from official team/game-day statements, then measure
each lineup signal against a new timestamped holdout.
