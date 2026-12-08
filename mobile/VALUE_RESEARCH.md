# Juju's core job: find prices worth investigating

**Job to be done:** When the NFL slate is open, find the few bets that might be mispriced at books I can use, show me the evidence immediately, and keep checking until the case changes. If nothing is sufficiently supported, say so.

## What users need, in order

| Job | What Juju does | What it must not do |
| --- | --- | --- |
| Find value without constant searching | Scan exact pregame lines across selected books. Rank distinct candidates; limit to the best few. | Force daily picks or interpret a larger payout as a stronger bet. |
| Decide whether there is an edge | Show the offered odds, break-even probability, benchmark, price/model sensitivity, what changed, primary evidence, strongest contrary evidence, and the conditions that invalidate the call. | Confuse correlation or news timing with causation; infer injury status from line movement. |
| Keep a decision current | Record the original claim and observe exact-price changes. Recheck the underlying evidence before notifying, expire before kickoff, and surface passes and withdrawals. | Alert merely because a number moved or because an old thesis once qualified. |
| Learn whether the process is useful | Log all opportunities and passes with observation times. Assess calibration, closing-price comparisons and returns after costs across enough decisions, not just wins. | Cherry-pick winners, evaluate on the same games used to tune, or treat closing price as ground truth. |

## What the research changed

- [Unabated's odds screen](https://www.unabated.com/tools/core/odds) already provides book prices, fair-market benchmarks and history. [Action Network](https://www.actionnetwork.com/app/) already provides tracking and alerts. Those are baseline capabilities; Juju should distinguish itself by integrating discovery, the clearest counterargument, and context-aware reassessment.
- [The Odds API v4](https://the-odds-api.com/liveapi/guides/v4/) exposes bookmaker/market update data and historical snapshots. Preserve the original provider update time and first-seen time. A recent app scan or ingestion does not make a stale quote fresh.
- [Pinnacle's NFL spread guide](https://www.pinnacle.com/betting-resources/en/football/how-to-bet-on-the-nfl-the-ultimate-nfl-betting-guide/796j2eypfmgtjwur) explains key spread numbers. Treat +3.5, +3 and +2.5 as distinct payoffs instead of mixing them in a consensus.

## Demo math and release gate

The exploratory half-point screen normalizes the two exact-line probabilities within each reference feed to remove its overround, takes the median across at least two distinct reference feeds, and computes expected net return as benchmark probability times decimal odds minus one. The low and high values use the minimum and maximum reference probabilities; this disagreement is not a confidence interval. References in the replay are fictional, distinct IDs do not prove statistical independence, and the demo threshold is not empirical. No real recommendations are produced. The engine withholds a score when quotes or references are invalid, when a critical evidence update invalidates the benchmark, or for integer spreads where push probability is not modeled.

To ship live, first connect existing server snapshots and verify event, side, spread, period and freshness end to end. Start in shadow mode. Compare the market baseline with an independently trained challenger on chronological, previously unseen slates. Freeze thresholds beforehand; report the number of candidates and passes, calibration and proper scoring, actual available prices, closing-line value and realized return with uncertainty. Verify data rights and every real player/news claim with a direct source and timestamp. Only promote a live recommendation after passing those gates; until then, call qualifying prices research signals. No betting execution.

## UI priority

Put the best candidate and its exact price above the fold. One screen should tell a user what Juju found, how much estimated value there is, and what could invalidate it. Keep two-sided inputs, scope, exact-line exclusions, and math one tap away. After a slate with no credible candidate, make the last check and the reason for passing visible rather than replacing the result with filler.
