# Juju product review: December 10 pilot

**User job:** In under ten minutes, tell me which spread, if any, is worth
a closer look, why, what exact price it applies to, and what would change it.
The product is the research and decision, not the odds board.

| Flow | What actually works | What blocks product readiness |
| --- | --- | --- |
| Open Juju | The private phone site now starts at real saved research; the old interactive demo is separate. | The native app still needs the same primary data connection. |
| Find a matchup | Verified spread snapshots for NFL, NBA and men's college; one phone flow opens the automated rationale and book prices. | No continuously refreshed authenticated read service; the next run is bounded, not always on. The Patriots kickoff collector started but saved no verified near-kickoff quote. |
| Research both sides | Real NFL official statuses and weather proved in one automated case; same-book line/price comparison works. | Deeper matchup signals and the strongest countercase are still missing. NBA injury identity needs official schedule corroboration; NCAA coverage is incomplete. |
| Trust the decision | A pass is explicit, saved quotes are timestamped, and unavailable signals are not invented. | Existing NFL models did not beat an odds-only baseline, so no probabilities, picks, or alerts qualify. |
| Check results | Settlement logic grades exact archived offers as cover, loss or push in tests. | Verify the first real pregame-to-final join before claiming automatic tracking is working. Demo watchlist and preferences are not live services. |

## Release sequence

1. Finish the bounded three-league live verification: timestamp a spread,
   produce a source-linked brief without manual prose, match the same contest
   to a final, and show that grade in this flow. Missing runs and delayed finals
   must stay visible. Verify each league independently.
2. Make this useful with no pick: what changed, best case on either side,
   strongest countercase, and what updates would change the decision.
   Prioritize confirmed QB availability plus opponent-adjusted passing in NFL,
   exact NBA tips and rotation/availability in NBA, team strength and neutral
   sites in men's college. Use timestamps and do not claim causality.
3. Demonstrate genuinely improved forecast performance per sport on unseen
   pregame data at the exact spread. Then expose calibrated cover probability
   and a clear price-specific decision. Do not add props, push alerts, or
   pricing until the beta can replace common research tabs.

Phone preview: the private root opens the agent report. Sample replay remains
available under its own route. The publishing loop can render the JSON with
`python -m backend.agent_slate private-run.json private-report.html`.

## December 11: implementation pass

- If a spread refresh fails, keep the original saved matchup brief and show
  the refresh failure. A scores failure leaves pending research intact; other
  leagues can still grade. Replaying the same scan does not erase or rewrite it.
- NBA uses the official daily game cards to resolve small differences between
  scheduled tip and the sportsbook feed. Only a unique ordered matchup on the
  same date, within 15 minutes, can bridge the discrepancy. Player status
  still requires the official PDF and a report under one hour old. The actual
  pregame cutoff is conservative; the provider's original offer stays unchanged
  for settlement. Only a previous-day NBA game marked final establishes a
  back-to-back. We don't guess how rested the other team was.
- The app generates team-by-team availability and rest context and separates
  what it knows from what it still needs to verify. It does not infer that a
  listed player starts, that news moved a line, or that the matchup signal
  creates a betting edge. NFL passing-matchup and college efficiency feeds
  remain unverified integration work.

## December 11 evening: slate and write-up audit

The private research home now separates a date-grouped upcoming schedule
from researched spreads. The schedule is derived from the latest saved
provider slate (up to seven days, only games that feed listed), independently
of the agent's 28-hour research window. It is not an official complete
schedule, a live quote, or a bet recommendation.

The user-facing status is Research only, or Watch if there is a specific
question about a named player's availability to revisit. Watch is not a lean
or alert. Don't use Pass until a version of the model has evaluated an offer.
Older records remain frozen, including their original language in storage.

Audit of the 7:10 p.m. ET live run:
- NBA: 8 of 9 briefs matched published injury status. Independently fetched
  the NBA’s Dec 11 7:00 p.m. ET report and daily games page, and verified
  the Knicks–Heat tip and each stored status for that matchup. The brief
  does not estimate rotation impact.
- Men’s college: 78 briefs had saved spreads but no verified matchup
  evidence (availability, efficiency, or venue/pace). Don't treat these as
  matchup analyses. The template should tell the reader what is missing.
- NFL: no new briefs within the research window; later games still appear in
  Upcoming. This run does not validate autonomous NFL matchup write-ups.
- The two available spread snapshots were nearly 25 hours apart, beyond the
  comparison window. No verified movement is not proof of unchanged odds.

Next release gate for readable research: have the app source specific
matchup evidence (e.g. who absorbs unavailable minutes and what that
changes), synthesize a case and countercase, cite each material claim, and
say when it cannot. Do not publish a probability or a pick merely because a
write-up can be generated.

## December 12: college bettor walkthrough

1. **Find today's board.** College defaults to today's unstarted ET games,
   with team search. Later dates and archive are separate. Verified on the
   saved December 12 slate and in an ET-midnight regression test.
2. **Separate research from listing.** Spreads-only is explicit. Games with
   matchup context appear first and have their own filter; there is no
   fabricated "best bets" ranking.
3. **Read both cases at the line.** The UNC–Georgetown pilot reads the
   official pregame PDF on demand, validates matchup/date and extracts
   three pairs of percentages. It generates two evidence-linked angles
   and a saved two-way quote; none of these are a prediction. Source
   registration is manual, the text is generated, and no credit or AI
   key is needed. The pilot will not attach after the confirmed tip.

Not release-ready for wagering decisions: the snapshot is not a fresh
market feed, two registered games are not slate-wide research, availability
and opponent-adjusted performance are incomplete, and no cover model
has qualified.

### Production-path staging test

The worker's optional `--college-official-notes` path discovers a supported
official PDF from a first-party media index. The worker checks identity,
date and tip, verifies the stat table, writes both sides with source links,
and freezes the write-up alongside the original market offer. It does not
add anything to a finished game; an unavailable or ambiguous source leaves
the market-only card intact. Two registered matchups are supported (UNC–Georgetown and Louisville–Kentucky).
The Kentucky adapter selects the date/opponent row in the school's official
index, validates both teams’ PDF covers and checks their stat tables precede
tip. The worker tries each adapter at most once per cycle; the UK adapter
fetches one index and two PDFs. No AI credentials or additional odds
requests are needed for this provider path.

We ran the actual worker and renderer using a saved real market snapshot in
a fresh staging ledger and fetched live official notes. This tests ingest,
source match, write, persist, and render without rewriting the prior pilot.
Both adapters ran in the same replay and emitted sourced briefs in the
private slate renderer for the original saved offers. Already frozen
decisions are not overwritten; the replay used a separate ledger with the
saved odds but no prior decision rows. It does not test fresh odds, broad
discovery, or calibrated picks.

Promotion gates: deploy a private authenticated server and scheduled worker;
verify current feed freshness and observable failures for multiple slates;
extend league coverage through repeatable first-party sources; qualify
cover probabilities on unseen data at exact offers; clear licensing and
release checks. Keep production and test secrets separated. An optional
OpenAI-backed search/writer would use Juju's server-side credential and its
own budget; interaction in ChatGPT is not a deployment dependency.

### Verdict-first college cards

A sourced case is **No pick · matchup reviewed**, not a model-verified pass.
A market-only game is **No read · matchup evidence missing**. The card starts
with the reason and one complete, mirrored same-book quote, flags it as
saved, and explains what margin covers that exact spread. It follows with
the two sourced angles and the evidence that could change the read. Price
or news triggers and cover percentages are not displayed without validation.

The movement view uses an earlier and latest verified observation of the
same book, side and market. The first observed quote is not assumed to be
the opener. Price-only changes are separate, contradictory book moves are
flagged, and no cause is inferred. When the saved quote has no comparable
movement, this is a coverage gap, not a claim that the market was quiet.

### Late-arriving research without repricing

If a supported official source becomes available after an offer was saved,
the worker makes a separate, timestamped supplemental record against that
decision's exact identity. It refuses to attach research checked at or
after the verified tip, and never changes the original price, source
records or decision ID. Reruns reuse the supplement without duplicate
writes or odds requests. The upcoming card shows when research was added;
the grading view keeps the frozen reasoning and later material separate.

### Coverage is visible, not inferred from the verdicts

Each league's worker report includes the latest saved market-scan timestamp,
a distinct refresh-failed or not-collected state, and counts of upcoming
briefs with research context versus market data alone. An empty slate or
source failure does not imply a pass, a quiet market or no scheduled games.
Read the receipt before evaluating coverage or considering a release.
