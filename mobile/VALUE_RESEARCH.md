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

## What a research case must say

Lead with the one or two observations that actually drive the decision, a counterargument, and what to watch next. Put price math after the explanation. Every finding has a named source and observation time; unsupported inputs are explicitly unavailable. The replay fixtures are not factual claims about the named teams or books.

| Input | Production source and treatment |
| --- | --- |
| Injury status | [NFL injury reports](https://www.nfl.com/injuries/) and official team updates. Separate practice status, game designation, and confirmed inactive. Join by game and player ID. Show which role matters and why. A previously unmodeled critical change suspends a call until the inputs are refreshed. |
| Line movement | [The Odds API](https://the-odds-api.com/liveapi/guides/v4/) snapshot history. Show opener, current book, exact price, and other books' movement. Keep point and juice changes separate; timestamp the move alongside news without implying causation. |
| Tickets vs. handle | A licensed splits feed. [VSiN's DraftKings view](https://data.vsin.com/draftkings/betting-splits/?display=table) is an example of book-scoped data, not a market-wide signal. Preserve source, market, observation time, and volume if available. Tickets and handle can suggest larger bets on average; they cannot identify professional bettors. Do not grade “sharp money” as a confirmed factor. Verify commercial access before integration. |
| Weather | [National Weather Service API](https://www.weather.gov/documentation/services-web-api) for stadium coordinates and the kickoff hour. Show update time, wind/gusts, precipitation and roof status. Use a model-supported direction and magnitude or leave weather as context. |
| Historical analogues | [nflverse schedules data dictionary](https://nflreadr.nflverse.com/articles/dictionary_schedules.html) plus time-stamped odds and approved context sources. State the pregame criteria, sample size, pushes and uncertainty. Do not join closing lines or postgame facts that weren’t knowable at decision time. Don’t invent a match when a field is missing. |

Evaluation should archive each pregame decision and raw evidence version, then attach outcomes after settlement. Compare market-only vs. market plus each proposed context signal on unseen weeks grouped by event; test for calibration and usable value at the actual offered price, not just win rate. If a signal fails that test, keep it as context rather than making it a numerical adjustment. Publishing a stronger model is a controlled release, not automatic retraining after a win or loss.
