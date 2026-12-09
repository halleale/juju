# Juju | Build brief

## Product promise
In under a minute, answer: “What’s the best available price for this exact NFL line, what does it imply, and is there enough evidence to act?” An honest pass is a successful outcome. The agent is the product; the odds board gives its answers a traceable foundation. The first end-to-end test starts with “Any value in the Bills game?” and ends with a sourced case for a price or an explicit pass.

## Milestones and exit criteria
1. **Prototype: browse → inspect → compare.** Expo/React Native + TypeScript. Show an NFL slate, game details and moneyline, spread and totals. Compare prices only for the same selection and point line; distinguish price comparison from a recommendation. Use clearly marked fictional data. Include a guided question that previews the answer format and clearly passes without live evidence. This preview is deterministic, not a connected AI model. Test the odds math and line-matching logic.
2. **Live private beta: make the data trustworthy.** Verify provider coverage, display and historical-storage terms, quotas, and cost before purchasing or integrating. Use a server-side adapter for secrets, stable event IDs and timestamps on every quote. Compare supported books and visible market coverage; reject invalid odds, never silently replace failed data with fixtures, and visibly mark stale or unavailable prices. Verify with recorded fixtures and manual comparisons against source prices. Then run on an actual iPhone and invite a small test group.
3. **Evidence and recommendations: earn the right to rank picks.** Collect snapshots as they were available at decision time. Start with a no-vig market baseline; distinguish break-even probability from an independent forecast. Use chronological holdouts with no look-ahead, report sample size, calibration and closing-line value, and show paper performance after vig without pretending it proves a future edge. Every published analysis needs its observed price and time, sources, uncertainty, and a pass when the evidence is insufficient. A language model may summarize checked inputs, not invent odds, injuries or probabilities.
4. **Launch review.** Verify applicable platform and jurisdiction rules, rights to display and store odds, privacy and responsible-gambling messaging before distribution. No real-money wagering, sportsbook accounts, payments, or affiliate links in v1. No parlays, player props, or extra leagues until the NFL loop works.

## What to measure
Start with five usability sessions. In each one, ask the participant to find the best price for the same line and explain why cheaper does not necessarily mean positive expected value. Track time and errors. For live beta, track stale/missing quotes and comparison mismatches before optimizing retention.

## Build management
One small milestone at a time. Keep scope, acceptance criteria, test results, and open decisions in this repo. Demo each milestone and review real device behavior before marking it done. Escalate decisions that involve spend, account access, distribution, or scope changes; don't block on reversible implementation choices.


## First provider to evaluate
Start with [The Odds API v4](https://the-odds-api.com/liveapi/guides/v4/index.html) for NFL h2h, spreads and totals. Its [terms](https://the-odds-api.com/terms-and-conditions.html) permit displaying its data in a commercial app but prohibit redistributing it as a data service. Confirm snapshot retention and launch rights before building a historical archive. Historical snapshots are a paid feature; do not buy access before sizing the test.

## First live agent ticket
- Accept one free-text NFL matchup question and resolve it to a verified event; ask a follow-up if the matchup is ambiguous.
- Retrieve time-stamped prices for the exact market and line, and source any factual context the answer relies on. Quote the sportsbook, line, price, and observation time.
- Return one short conclusion, the price needed for any claimed edge, and the reason to pass if a quote is stale, evidence is missing, or a probability estimate is not validated.
- Before calling it done, test a normal matchup, an ambiguous matchup, a moved line, an unavailable feed and a game with no usable edge. Try the flow on a physical iPhone.

## Revised product direction: briefing first
The primary job is “keep an eye on the market for me so I don’t have to keep checking.” On open, show where the agent looked, when it checked, which exact lines it would review, and what it is waiting for. User preferences scope the books and alerts; they do not change the evidence or market math.

The interactive replay demonstrates a price improving, an opt-in watch triggering once, and new injury context invalidating the watch. Live rollout requires a server-side feed, actual observation timestamps and coverage, freshness and kickoff guards, reason changes grounded in sources, persisted preferences and watches, and explicit opt-in notification controls. Keep recommendations separate from raw market price signals until there is a validated estimate. The next release gate is one NFL game and one real exact-spread watch on a physical iPhone.
