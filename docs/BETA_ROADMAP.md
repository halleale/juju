# Juju: from owner pilot to a useful research beta

Juju should save bettors a research tab, not persuade them to place more bets. The core loop is: find an upcoming game, see what changed and why it matters at the exact line, and decide what to do next, including nothing.

The MVP includes spread recommendations. The owner pilot and any invite-only research preview are testing stages, not a substitute for picks. Develop NFL, NBA, and men’s college basketball in parallel; each league must clear its own evidence gate before its picks go live.

## 1. Prove the NFL workflow in the owner pilot

- Run on a persistent scheduler per kickoff group. Freeze the exact book, spread, price, timestamps and comparison baseline 75–60 minutes before kickoff. Publish test status independently of NBA and college data.
- Every scheduled game must show a saved forecast or a clear reason it was not run or was skipped. Never silently drop a game, double-spend on retry, or backfill a late forecast as on-time.
- Grade the frozen offers after finals; retain original lines, pushes and timestamps. Add run monitoring and a recovery checklist. Keep odds credentials server-side and apply usage caps.
- Exit test: one bounded kickoff group, then one fully unattended NFL slate. Reconcile the schedule, receipts, grading and signed-in phone view. No unexplained misses or stale quotes displayed as live.

**Dec 21 owner-pilot order.** Make the slate and pick record dependable before adding model inputs.
1. **Engineering:** Verify the independent NFL schedule snapshot and provider-to-schedule crosswalk. Then rehearse claim, skip, and exact-offer grading through a restart on a persistent staging host. Missing odds cannot remove a scheduled game.
2. **Design:** In signed-in Today, distinguish Awaiting window, Not run, and Skipped from an evaluated Pass. If the schedule cannot be verified, say so rather than showing an empty slate. Put the original price, capture time, and reason in the existing game detail.
3. **Product:** Run a single capped private kickoff group only after approval. Reconcile its statuses and grades before requesting an unattended slate. These checks prove the workflow, not an edge. Keep NBA and college research and validation separate so neither can hide NFL results.

## 2. Run a small, free pre-MVP research preview

- Start with 5–10 invited testers over two slates. NFL is first; NBA and men's college basketball enter as separately verified research feeds. Distinguish an older archive from current coverage. No picks required.
- Today shows what changed; Upcoming makes any game easy to find. Each game starts with the strongest sourced reason, the strongest countercase, and the exact book, line and freshness. Evidence and line history are one tap away.
- Make Watch useful in the background: opt-in alerts only for a named change or exact price, with no duplicates. Do not imply background alerts exist until they are verified.
- Proposed beta gates: verify invite isolation, privacy and support flow; test 320px and 390px; at least 80% of observed testers can explain the status and reason in ten seconds. The primary signal is how many weekly testers say Juju saved them a manual research check and helped them decide, including a pass. Collect qualitative examples before expanding invitations.

## 3. Validate and ship spread recommendations for the MVP

- At the exact spread, separate the side more likely to cover from whether the price is worth it. Show the dominant sourced factor and countercase. Mark a weak evaluated edge Pass, and missing or late inputs Not evaluated.
- NFL starts with a market-anchored discrete margin model and lagged passing/protection; verify quarterback replacement and inactives before learning those adjustments. NBA starts with opponent-adjusted team margin, then tests rest/travel and timestamped availability. Men’s college starts with team margin and verified neutral courts, then tests adjusted efficiency, pace and roster context. Keep track of which research actually moves the estimate; untested signals stay explanatory.
- Predeclare the evaluation window, baseline, held-out protocol, and sufficient sample before grading new cohorts. Compare against the same-time market at the same offer; check calibration, log loss and uncertainty, including pushes.
- Only expose forecast probabilities or priced picks after a repeatable out-of-sample improvement, operational review, data-rights and responsible-use review, and explicit approval. Keep research-only modes for leagues that do not qualify. No automated wager placement.
- Defer props, parlays, paid betting splits and monetization until the core research loop produces repeat use.

Merging research code does not deploy it, spend odds credits, invite users, or enable recommendations.
