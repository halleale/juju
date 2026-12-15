# Autonomous Juju pilot

The private pilot records NFL, NBA and men's college basketball spreads
within 28 hours of kickoff. For each verified offer it saves the actual
book, line, price, provider quote timestamp, and immutable pregame decision.
An official injury status attaches only when its matchup and timing checks pass.
NFL weather is available with a matching reviewed outdoor-venue configuration.
No college availability inference, web-generated injury statuses, or weather
adjustments appear as facts. Sources and gaps are shown separately.

After a final, the same provider's exact event ID, teams, and kickoff must
match. Juju calculates a cover, loss, or push from the **saved** spread.
Unmatched and live games remain ungraded. Different offers on the same
game are logged separately but are not independent backtest observations.
This proves the collection and decision loop, not an edge or profitable model.

```sh
# Reuse private saved snapshots; no network calls.
python -m backend.agent_cycle --db /private/juju.sqlite --html /private/brief.html
# Scheduled run; server-side key, existing credit limits, no retries.
python -m backend.agent_cycle --db /private/juju.sqlite --collect --html /private/brief.html
```

A run uses at most three one-region spreads requests and two credits per
league that has a saved offer awaiting a final, at most nine planned credits.
It uses the shared credit ledger and a zero-credit preflight. A cached quote
is not billed twice. Budget blocks, time mismatches and failed collectors do
not result in a new pick or silently fabricated data. JSON/HTML contain
licensed offer data and belong only in the private pilot.

Next: automatic late-news verification for material movements (not every
game); dependable college availability and NBA tip-off identity mapping;
a confirmed pregame quarterback dataset and independently qualified forecasts.
