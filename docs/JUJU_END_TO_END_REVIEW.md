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
