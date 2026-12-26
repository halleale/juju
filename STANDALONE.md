# Juju standalone rollout

The repository is the source of truth. Juju's production processes are not
coding agents. Both development tools may submit code changes through pull
requests; neither owns the scheduler, credentials, database, or live research.

## Runtime

One Docker image, two process roles, one PostgreSQL database:
- **web**: FastAPI serves the mobile-first React bundle, owner login, stored
  schedules, and saved research. The web process has no provider credentials.
  Refresh reloads stored data; it never initiates acquisition.
- **worker**: headless background worker, no public port, one active cycle
  protected by a PostgreSQL advisory lock; a separate shared cycle lock also
  serializes saved-data research and prospective grading. It owns provider keys, scheduling
  and import/settlement. Historical research remains append-only.
- **database**: persistent, backed-up PostgreSQL. Production roles fail closed
  if PostgreSQL is unavailable. SQLite is for local offline tests only.

`compose.standalone.yml` is a portable two-process reference deployment,
not a provisioned environment. Supply an existing or newly approved managed
PostgreSQL connection with TLS verification, and put a TLS reverse proxy in
front of the private loopback-bound web port. Do not expose the database or
worker publicly. Session-pinned PostgreSQL connections are required; do not
use a transaction pooler for the session advisory lock.

Copy `.env.standalone.example` to a private mode-0600 file; use the hosting
provider's secrets manager for every production credential. GitHub Actions
secrets do not automatically appear in the host runtime. The web container
receives owner authentication secrets but not provider keys. The worker
receives provider keys but not owner password/session secret. Explicit
`JUJU_AUTH_MODE=local` rejects Cursor identity, gateway, and development
loopback bypass; legacy deployment adapters are retained only for compatibility.

## Cutover gates

1. Keep all old collectors and paid research disabled. Remove existing hosted
   worker, scheduled cron, and user-triggered refresh paths before activation.
2. Provision staging and production PostgreSQL, back up the old store, and
   verify actual restores. Use `LEGACY_IMPORT.md` for the offline archival
   import. The isolated PostgreSQL migration is verified in CI using synthetic fixtures;
   test actual restore on hosted staging before permitting a production migration. Keep raw historical
   odds out of the current market namespace until exact source/identity
   normalization has been reviewed. Never commit the data, secrets, or DB.
3. Verify `/health` for process liveness, `/ready` for configured DB
   connectivity, and authenticated reads of all three leagues. Simulate
   multiple workers, restart during a request, stale quote, and quota drift.
   Verify logout/session handling and TLS on the actual host.
4. Reconcile the provider billing-period usage against actual current receipts
   and ensure every other consumer of the key is stopped. The shared
   `provider_control` row is deliberately absent by default; setting keys
   or `JUJU_LIVE_COLLECTION=1` alone cannot turn acquisition on. The worker
   also requires a shared PostgreSQL lock and a durable pending request claim.
   A failed or ambiguous request remains pending and blocks subsequent
   acquisition until independently reconciled. Never reset usage counters
   or a pending claim to get around this stop condition. Confirm the actual provider billing-cycle boundary; the operator control
   period uses explicit authorized ISO timestamps `start/end` (end exclusive),
   not a calendar month.
5. Paid OpenAI research has a separate default-off activation flag and
   lifetime micro-dollar ledger with a worst-case reservation per game.
   Require independently verified prior accounted spend and prepaid remaining
   balance, dated price proof, authorized expiry, and exact provider receipts.
   No assumed opening balance or provider key expiry is embedded in source.
   No retry or model fallback; ambiguous cost stops subsequent requests.
   Validate this guard in staging before enabling it. Current historical
   receipts and exact market data may be reviewed without paid research.
6. Enable the one worker only after those checks pass, using the existing
   included quota and a conservative daily cap. Observe a complete live
   acquisition cycle, confirm provider debit and saved exact timestamped
   rows, then verify the signed-in UI. Enable further capabilities separately.
7. Retire legacy schedules and deploys only after successful reconciliation;
   retain recoverable backups. Rollback is hold first, then restore the last
   known good version and database.

## What this branch verifies offline

- Recovered source data can be migrated idempotently without a provider call.
- Genuine fresh schedule-only fixtures can appear independently of quotes in
  NFL, NBA and men's college basketball; upcoming dates are selectable.
  Verified legacy proofs expire rather than masquerade as current. The
  standalone worker stores actual provider event-list observations for
  future schedule display; these do not establish complete official coverage.
- Current native market quotes must match event, period, selection, exact
  line, and capture time across a mirrored pair. DraftKings is the reference;
  FanDuel is a check. Market no-vig values are not calibrated forecasts.
- The UI never labels an unvalidated market comparison as a betting pick or
  assigns it a stake; existing experimental model work is not auto-promoted.
- The prospective cutoff registry and exact-offer grading run under the
  shared cycle lock, retain explicit abstentions for existing saved decisions,
  and do not activate a model. Schedule-only fixture alignment is still required
  for full prospective denominator coverage.
- CI includes a disposable local mobile Chromium smoke for authenticated
  navigation, matchup tabs, schedule-only details, results and read-only refresh.
  No real credentials, provider calls, or historical data are used there.

## Remaining work

Prove PostgreSQL concurrency, worker restart and hosted health in a real
staging environment; complete native official schedule/source adapters and
historical odds/result training mappings; connect real pregame evidence to
sport-specific prospectively graded models; verify the cumulative AI budget
guard and actual provider pricing/receipts. Activate none of these paid paths on the basis of local tests alone.

### Owner-only hosted email sign-in

For an owner-only staging site, enable email sign-in in Supabase Auth, create
one confirmed user, disable public signups and anonymous sign-ins, and set
the site's exact HTTPS origin as the Auth Site URL. Keep the default
magic-link email (the free SMTP service limits recipients and frequency).
For public production, configure supported SMTP and review session revocation
and rate limits before adding other users.

Set `JUJU_AUTH_MODE=supabase_otp`, `JUJU_SUPABASE_URL`,
`JUJU_SUPABASE_PUBLISHABLE_KEY`, `JUJU_SUPABASE_OWNER_EMAIL`, and
`JUJU_SUPABASE_OWNER_ID` on the **web** service only. Use a publishable key,
never a service role or secret. Keep `JUJU_AUTH_SECRET` independently generated
and server-side. The UUID and email must both match the authenticated Auth
record. In this mode old password sessions and other bearer/gateway/loopback
identities cannot authorize data access. The UI clears link fragments and
exchanges Supabase's short-lived authenticated access token for a secure,
HttpOnly Juju session cookie; no provider token is stored by the UI.
Opening Juju does not trigger odds or AI calls. Sign-in email delivery is a
separate authenticated flow. Test the actual hosted link from an owner device
before promoting the staging deployment.

## Saved research latency

Keep the Railway web and worker deployment regions as close as possible to
the PostgreSQL database (Juju Staging is in US East, `us-east-1`). Confirm
the actual service regions in Railway before moving either service, and
check readiness and the worker heartbeat after any redeployment. Keep the
existing session-mode/direct TLS connection; do not switch to transaction
pooling for the worker's session advisory locks.

The saved-data slate, game, feed, performance, ops, learning and bankroll
reads use a request-local read-only database connection in standalone web
mode. Schema initialization remains startup-owned. The slate batches saved
event research and indexes odds history once per request; the next request
reads fresh data rather than a shared stale cache.

After deployment, use an authenticated staging session to measure at least
20 warm slate requests with a representative multi-game slate. Record the
end-to-end response latency and the `Server-Timing: app;dur=...` header
(p50/p95), check Railway's slow-read logs, and compare Supabase connection
and schema creation log rates over equivalent traffic windows. The initial
target is warm slate API p95 under 500 ms and no schema DDL in page requests.
These are targets, not claims from local SQLite tests. Do not enable paid
collection to run the benchmark. If latency remains high, profile the SQL
and payload size before adding cross-request connection or response pooling.
