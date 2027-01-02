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

## Hosted private database and service startup

Juju's web client uses its authenticated FastAPI, not the Supabase Data API.
The standalone web and worker now require **the same explicitly selected,
pre-existing private schema**, plus a direct or session-mode PostgreSQL TCP
connection with `sslmode=verify-full`. Use the provider's CA certificate in
`sslrootcert` (or its documented trusted root path); do not use
`sslmode=require` or a transaction pooler. The standard transaction-pooler
port 6543 and DSN search-path overrides are refused. Each actual connection
sets and checks its private schema, rejects public/API role access, and avoids
public-schema fallback. Juju enables RLS on its own application tables; it creates no
client policies, since only the backend database owner should read them.
Never add the schema to Supabase's exposed schemas. Confirm that the startup
role owns the tables, and keep its password in the host secret manager.

The existing Juju Staging project has an isolated `juju_staging_v1` schema.
After selecting that target, initialize with the same Docker image for both
services. The image's default command runs a redacted startup preflight and
dispatches according to the explicit role; do not override the image command
with an unguarded web/worker start.

| Runtime configuration | Web | Worker |
| --- | --- | --- |
| `JUJU_RUNTIME_ROLE` | `web` | `worker` |
| `DATABASE_URL` / `JUJU_DB_SCHEMA` | Same private database / `juju_staging_v1` | Same private database / `juju_staging_v1` |
| `JUJU_AUTH_MODE` / `JUJU_COOKIE_SECURE` | `supabase_otp` / `1` (or local for isolated testing) | `local` / `1` |
| `JUJU_LIVE_COLLECTION` / `JUJU_LIVE_AI_RESEARCH` | `0` / `0` | `0` / `0` |
| `JUJU_OWNER_PASSWORD` / `JUJU_AUTH_SECRET` | Password only for local mode; session secret required | Absent |
| `ODDS_API_KEY` / `OPENAI_API_KEY` | Absent | Leave absent for initial staging |
| `JUJU_SAMPLE_DATA` / `JUJU_HOSTED_WORKER` / `JUJU_TRUSTED_GATEWAY` / `RESEARCH_ALLOW_LOOPBACK_DEV` | All `0` | All `0` |
| `JUJU_WORKER_INTERVAL` | Not needed | `300` |

The hosted web service should route only its HTTPS frontend to the container's
`PORT` (default 8000), use `/ready` for a database-aware health check, and set
`RESEARCH_CORS_ORIGINS` to its actual HTTPS origin. The worker has no public
domain or inbound port. Use the same code revision on both services. A
staging schema defaults to held collection with separate opt-ins for the bounded odds cron
and a time-limited worker research trial described below. Production uses a separately provisioned
`juju_prod_*` schema and all the cutover gates above; no automatic table
move, copy, or credential rotation is performed.

First startup creates tables only after the target and grants are verified.
The standalone image is intentionally built without local environment files,
dependencies, generated builds, database files or test fixtures in its
build context. Running the preflight never contacts a sports/AI provider;
`/health` is liveness, while `/ready` confirms the database. After deploying
to a real staging host also verify the actual TLS chain, worker receipts,
auth and no-provider-call behavior with a restored archive. A healthy
Supabase project alone does not establish that the Railway app is running.

## Deployment reliability and staging recovery

Release the same reviewed Git revision to both Railway services. Startup is the
only place that creates/migrates application tables in standalone mode; /ready
checks the exact schema version and all twelve owner-owned RLS tables without
repairing them. Startup refuses unexpected table ownership, forced RLS and
public/API grants. Existing staging tables are owned by the application role;
the Supabase control-plane migration account may not have permission to
alter them. Run the image's guarded owner-role startup (not a privileged
password reset) and confirm the checks. Existing tables and source archive
are retained. No API-role policies are needed for the private owner-only
backend, and the archive staging table is left alone.

Keep the owner-auth and paid-provider credentials split between services.
Prospective least-privilege database login roles are a separate change: web
must still write user/login/chat/watch settings; worker must write receipts,
settlement, validation and notification deliveries. Do not switch either
service to a non-owner login until an explicit per-operation grant/policy
matrix and migration-role bootstrap have passed real PostgreSQL integration
tests. Never use an admin/service-role key in the client.

**Railway configuration (operator):** web: set deployment healthcheck to
`/ready` and use restart-on-failure; worker: no public port, one replica and
continuous mode by default, or the explicitly configured external cron mode below. When collection is held, the worker runs saved-data replay
on the configured interval rather than initiating paid acquisition. Check
`/health/worker` separately from web readiness using an independent uptime
monitor every 5 minutes. A missing, failed, future or stale receipt returns
503; successful saved replay/explicit verified hold is healthy as a process,
not evidence of live feed freshness. Default heartbeat deadline is 15 minutes
(or three configured intervals if longer). Do not wire the worker probe to the
web rollout healthcheck: disabling an unhealthy worker must not take web down.
Point alerts to the owner's chosen verified destination; verify alert delivery
and recovery. The independent read-only command is:

```sh
python -m backend.check_operations --inventory
```

It returns 0 on a recent healthy cycle, 2 on an unhealthy worker, 1 for database
or schema failure. The authenticated ops view also reports budget ledgers,
missing pregame quotes and injury receipts, and missed registrations for
observed fixtures. Local credit reservations are not provider invoices.
Missing ledgers and unconnected Railway/Supabase billing remain unknown,
not zero. Review platform spend caps and invoices separately before activation.

The PostgreSQL connection path now bounds connections per process (eight),
connection setup, queries and lock acquisition, and adds indexes for
provider-wide receipt ordering and provider usage. No transaction-mode pooler
or connection pool replaces session-pinned advisory locks. Benchmark actual
latency and connection pressure before configuring a reusable session pool.

**Backup policy:** verify the Supabase project's actual backup/PITR availability;
set a daily backup and retention target (initial proposal: 7 daily copies and a
weekly restore exercise) in a private backup destination with encryption and
restricted access. For a manual backup use the verified session/direct DSN
from the secret manager; never put it in command arguments or logs. Run
`pg_dump --format=custom --schema=juju_staging_v1 --file=PRIVATE_FILE` with
libpq connection environment variables, then restore with `pg_restore
--exit-on-error --no-owner --no-acl --dbname=ISOLATED_RESTORE_DB PRIVATE_FILE`
into an approved, isolated staging restore database. Check the owner-role
preflight, exact counts and representative source digests, zero new paid
claims, RLS, login and saved reads. CI now tests a disposable database's
private-schema backup and restore, not a managed-host recovery. Never restore
over the live database. Do not publish a backup, database URL or archive.
Verify costs, storage, retention and actual recovery with the hosting agent.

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

## Read-only release acceptance

Before a **saved-data-only staging** rollout, record a UTC cutoff and the full
reviewed Git commit SHA. Railway GitHub-triggered deployments supply
`RAILWAY_GIT_COMMIT_SHA`; for a non-Git deployment use `JUJU_RELEASE_SHA`
set to the actual artifact's Git revision on both services. Conflicting or
missing values cannot certify a release. Do not override the Railway SHA
to make a mismatch pass. The worker stamps its completed receipt with the
revision and the two acquisition flags; legacy receipts cannot pass the
new release check.

After both deploy and the worker completes two consecutive cycles, run from
the **deployed web service's environment** (substitute the actual reviewed SHA
and cutoff taken before the rollout):

```sh
python -m backend.check_operations --release REVIEWED_FULL_GIT_SHA --since UTC_ROLLOUT_TIMESTAMP
```

The command uses one read-only PostgreSQL transaction: it checks private
schema/RLS readiness, matching web and worker revisions, two healthy validated
saved-data cycles begun after the cutoff and separated by the configured
recurring interval, both worker paid flags disabled,
zero post-cutoff paid claim/positive usage rows, and no pending claims.
It returns 0 on pass, 2 on failed checks, or 1 when configuration/database
verification is unavailable. It does not migrate, run a worker cycle,
access any provider, print connection details or activate paid collection.
A failed check blocks acceptance; do not replace old receipts or reset
ledgers to make it green.

For an independent frequent worker health check use the cheaper
`python -m backend.check_operations --probe` (schema readiness and heartbeat
only). A recent one-shot receipt is not a healthy worker: the standalone
worker defaults to 300 seconds, refuses `--once` and intervals outside
30–3600 seconds, and records the actual CLI interval rather than an environment
hint. Local one-shot commands remain available and are explicitly reported as
zero interval. Unexpected worker-cycle exceptions now also attempt to write a
redacted failure receipt while holding the worker lock; a busy worker never
overwrites another worker's heartbeat. Keep `--inventory` for fuller
diagnostics rather than frequent polling.

For the odds pilot, run `python -m backend.check_operations --collection`
from an independent monitor with read access. It exits 2 for an unhealthy
worker, held collection, replay mode, an overdue cron receipt (two intervals
plus five minutes), or two consecutive failed checks for one league. It looks
back up to 12 receipts, skipping fresh cache hits and resetting on an empty
schedule. Checks distinguish provider errors, unavailable schedules, a due
pull without a new scan, and near starts with no matching current spread.
Last scan and last confirmed successful refresh are separate. Older receipts
may lack detailed checks. A successful check cannot establish coverage of
individual games. Route nonzero results to the on-call owner, deduplicate
by environment and affected league, and resolve after a successful check.
Keep the existing heartbeat probe separate so a provider pause does not
restart the web service. The check reads stored records and sends no alerts
on its own.

This gate is for a held staging rollout only, not live collection.
It cannot prove replica count, invoice totals, actual hosted backup/restore,
email delivery or phone UX. The operator must still confirm one worker,
stop the old deployment's acquisition paths before rollout, validate the
real login/slate on a phone, check actual provider invoices and quotas, and
verify backups independently. Existing provider claims are retained and
only new claims at or after the cutoff block the rollout, while pending
claims from any period block acceptance.

### Existing bounded odds-only cron pilot

The current Railway staging worker is externally scheduled every 30 minutes,
not a continuous five-minute collector. Preserve its schedule and existing
credit ceiling rather than starting a second collector. The owner explicitly
approved preserving this live odds pilot; default staging remains held.

Worker environment (retain existing private DATABASE_URL and Odds API secret):

```sh
JUJU_RUNTIME_ROLE=worker
JUJU_DB_SCHEMA=juju_staging_v1
JUJU_WORKER_EXECUTION=cron
JUJU_WORKER_INTERVAL=1800
JUJU_STAGING_ODDS_PILOT=1
JUJU_LIVE_COLLECTION=1
JUJU_LIVE_AI_RESEARCH=0
ODDS_DAILY_CREDIT_LIMIT=240
ODDS_MONTHLY_CREDIT_LIMIT=19000
```

Keep the staging Railway cron schedule `25,55 * * * *` and one replica.
The image's guarded entry point runs one cycle; the older Railway custom
start command may still run `backend.worker --collect --once` because the
worker validates the explicit role/mode and private schema before opening it.
Web never receives provider credentials and never enables the pilot. If required
by the existing database URL, retain the verified TLS CA bootstrap before either
entry point. The web startup script now runs the owner migration even when
directly invoked by that custom command. All migrations are additive; verify
actual owner access and RLS after startup, not just CI.

To verify this specific existing pilot (not the held staging mode), run the
same read-only release verifier with `--odds-pilot`. Wait for two ordinary
scheduled runs; do not trigger extra paid runs just to pass the test. The
check requires matching revisions and two successful validated cron receipts
with the bounded credits, no new AI claims and no pending odds claims.
An already-pending AI claim remains held and visible; this does not certify AI
research, release its reservation, or authorize more spending. The provider
quota reconciliation and worker locks still apply to every real request.
The operator must separately verify the Railway schedule and actual external
provider usage. Keep the odds-only deployment separate from the research trial.

### Optional one-time research trial

Only after operator approval, verify current prepaid funds, prior usage and
both model and search pricing. Keep one existing cron worker and its odds
limits. Set both `JUJU_STAGING_RESEARCH_PILOT=1` and `JUJU_LIVE_AI_RESEARCH=1`
on that worker only. Supply the reconciled opening floor in
`JUJU_AI_OPENING_FLOOR_MICROS`, the UTC deadline in `JUJU_AI_AUTHORIZED_UNTIL`,
and private `JUJU_AI_TRIAL_APPROVAL` as six comma-separated values in order.

1. UTC evidence time, at most 24 hours before the deadline
2. Remaining prepaid microdollars
3. Authorized incremental microdollars, at most two full reservations
4. SHA-256 of dated billing evidence
5. SHA-256 of dated pricing evidence
6. Exact request digest of the one past, receipt-less reservation approved for full accounting

The first eligible reservation atomically replaces the expired approval and
records the old request as charged_unverified at its full cost. No receipt is
fabricated. Any new ambiguous charge blocks further spending. One eligible game
per league may run each cycle. An unsuccessful result ends that cycle's research.
Expiry or exhaustion holds research independently of odds. Revert both opt-ins
to zero after the trial. The odds-only release verifier cannot certify this trial.

### Operator access boundary

The authenticated configured owner (or explicit direct loopback development) is required for `/api/ops`, shared `/api/bankroll` reads and writes, and model promotion/rollback. Other authenticated research identities, including trusted gateway users and service tokens, cannot access these controls even if their display name equals the owner's. Keep this boundary in place until multi-user settings and administrative roles have been independently tested. This does not enable public signups.

Non-owner research views also omit nested shared sizing/settings, provider quota and internal operational receipts. The public-facing operations summary retains only a coverage indicator. Before public rollout replace this transitional filter with an explicitly allowlisted response contract and cross-account tests; it is not a public-launch approval.

### Review missing and corrected finals

Run `python -m backend.check_operations --settlements` against the operator's
database or pass `--db PATH` for an offline copy. The check reads the past 28
days of started decisions, including games outside the two-day score collection
window. It never calls a provider, spends credits, changes offers or writes grades.
Exit code 2 means no records, an unresolved record or incomplete history.
Exit code 1 means the check itself failed.

The worker checks saved finals before reserving score credits. Only a league
with missing finals inside the two-day window can trigger a score lookup.
Exact archived receipts can settle all original offers together, even when a
later response is empty. Changed starts, contradictory scores and partial
offer sets stay in review. The report separates late missing finals from
active collection and counts original offers by reason. Existing grades
remain immutable. The forecast validation ledger is separate.

- For `missing_final`, check the source receipt. A game may still be in progress.
  Review older rows separately when `outsideCollectionWindow` is true.
- For `start_mismatch`, compare the original and reported starts and verify
  the event and both teams. Retain both times. Do not edit the frozen offer.
- For `correction_review`, preserve both the previous grade and newer evidence.
  Resolve conflicts before reporting results.
- `ready_for_review` previews the original offers against an exact archived
  final. Preview counts are per offer. They do not enter the performance record.

### Replay pregame collection timing

Run `python -m backend.check_operations --cadence` on the operator database.
This read-only study compares starts from the last seven days with saved
registrations. It excludes ambiguous identities, counts fixtures first seen
too late, and checks both sides of a saved spread at capture and registration.
The age metric uses the older leg of the freshest qualifying pair per game.
A missing age means there was no qualifying pair. Exit 2 means a league has
no usable games, history spans less than a week or the read limit was reached.
Exit 0 describes sample availability only. Check the evidence counts separately.
An early observation cannot establish uninterrupted coverage or official completeness.

The historical simulation compares UTC :00 and :30 slots with league pulls 67 and 70 minutes
before tip. A game must already be known at dispatch. Delay is elapsed time
through saving the result. Retry scenarios assume every first request fails
and one retry completes three minutes later if still inside the window.
Credits assume one spreads-only request per distinct league and dispatch time,
including late responses. Half-hour costs cover only slots serving the window.
These are timing opportunities, excluding other worker traffic, availability
of prices and context, and cache policy. Do not use them as a billing forecast.
The command changes no schedule, credits, grades or validation records.

The default operator check and `--collection` also report `researchCapacity`.
Compare the remaining authorization and the per-request reservation in
millionths of a dollar. A positive balance can still be too small for one
request. This diagnostic never authorizes a call, changes a cap or fails
the odds check when the separate research budget runs out.

The cadence report's `nextDay` section previews fresh provider listings over
the next 24 hours. It groups starts by league and UTC instant. A missing
half-hour slot (:25 or :55 UTC) means no remaining scheduled dispatch fits with a five-minute
delay. Closed windows, registered IDs and conflicting listings are separate.
The 70-minute estimate covers only future first requests for spreads.
A stale or unavailable listing cannot establish that there are no games.

Fixture reports count one public scoreboard ID and one market ID together
only for identical league, ordered teams and UTC start. Reused IDs at other
times remain ambiguous. This reporting rule never assigns a price or result
to a different ID. When a newer provider listing changes a frozen matchup,
the reader hides earlier offers and the worker omits it from paid research.

An operator may increase an initialized trial's total allocation on the
worker only with `JUJU_AI_TRIAL_CAP_MICROS`. Use an explicitly approved total
in integer millionths of a dollar, including the opening floor and every prior
charge. The first successful reservation updates the cap atomically. The
amount cannot exceed the prepaid evidence or the trial ceiling. The original
approval, expiration and pending-claim protections remain mandatory. Removing
the setting after expansion holds further research. It never renews the trial.

With an expanded locally budgeted trial, eligible games are processed sequentially in league
rounds, up to six per cycle, prioritizing games approaching the end of their
research window. Unusable duplicate searches are skipped. Other failures stop the batch. A local odds
cycle budget limit alone allows research for saved games with matching fresh
provider listings. Other odds holds still stop the cycle.

### OpenAI-managed research spending

Set `JUJU_AI_SPEND_CONTROL=openai` only on the opted-in staging research
worker. This is an ongoing opt-in. OpenAI controls
spending in this mode. Local trial amounts and expiration apply only to local mode.
Check the project's enforced limits and auto-recharge settings first.
An alert alone cannot stop spending. The default mode is `local`.

Provider-managed attempts use zero local reservation and retain the unique
game key before network I/O. Zero in these ledger fields means externally
billed, never free. Consult OpenAI for costs. A timeout consumes that game's
attempt. A completed response with one completed search and a second search
still in progress is unusable. Skip it and continue the queue. For matching
legacy pending receipts, verify the stored digest and bounded usage before
marking the full original reservation charged but unverified. Other ambiguous
legacy claims still require reconciliation. Disable live research to stop.
Switching back to local accounting requires reconciling external history.

The OpenAI-managed worker checks the enabled control row, pinned model,
unresolved legacy claims and exact game identity before research. It can
start up to 18 requests in eight minutes, one at a time, every half hour.
Urgent games go first, then leagues take turns. A missing citation skips
that report. Provider errors stop the batch. No missed request is retried
for the same event. To pause research, set the worker spend control to
`local` and both AI acquisition and research pilot flags to zero together.
The odds schedule stays independent.

Source-linked observations do not enable picks. Prefer current facts over
past meetings. Filter series records, blanket injury assurances and tip
times when parsing and reading cached evidence. Retain the original receipt.

### Staging market pacing and court verification

After free quota and event checks the staging worker prices each planned
request separately against the remaining daily, monthly and provider limits.
Reserve two credits for each league dispatch that can capture spreads at
60–75 minutes before start, including dispatches before UTC midnight for
games after midnight. If funds are tight, larger groups go first, with ties
going to the earlier slot. Pace discretionary spending by UTC hour with
two hours of headroom. A scheduled price is never a substitute for an
observed, current pair. Score polls for missing results wait two hours after
basketball starts or three after football starts and reuse receipts for two
hours per league. Quota reconciliation and atomic reservations still apply.

The worker checks the public scoreboard for an explicit boolean neutral-site
designation for today's basketball games, cached for three hours. Require
one ordered team match within the existing 15-minute schedule tolerance.
Use only source observations available by capture. This join carries venue
metadata only. Market and final matching continue to require exact identity.
A model needs at least 20 verified games and three per team. Forecasts stay
private. Do not rewrite previous registrations or infer venue from home labels.

### Optional Google sign-in (owner-only staging)

Use the existing Supabase project, confirmed owner UUID/email, and private
signup settings. Create a dedicated Google Cloud OAuth **Web application**
with an external testing audience limited to the owner. Request only the
basic OpenID, email and profile scopes. Set the authorized JavaScript origin
to the exact app HTTPS origin and the authorized redirect URI to the project's
`https://<project-ref>.supabase.co/auth/v1/callback`. Configure its client ID
and secret in Supabase Auth's Google provider settings, never in this repo
or the web runtime. Keep public signups and anonymous access disabled.

In Supabase Auth URL configuration, add the exact application callback
`https://<app-host>/api/auth/google/callback` (no wildcard). Keep the existing
site URL and email login fallback. Set `JUJU_GOOGLE_OAUTH_ENABLED=1` and
`JUJU_GOOGLE_REDIRECT_URL` to that exact URL on the **web** service only, after
provider setup is verified. No Google credentials are required in Railway.

The browser redirects through Supabase and Google using PKCE. The verifier
is kept in a short-lived secure HttpOnly cookie. The server exchanges the
one-time code against the configured project's Auth endpoint, checks the
existing owner UUID, confirmed email and Google identity, and issues the same
secure Juju session cookie used by email sign-in. No OAuth tokens are stored
in browser storage. Wrong accounts and canceled/expired flows fail closed.

Before enabling, verify callback configuration, then test from a real iPhone
with the owner's Google account, account chooser cancellation, logout,
another account denied, and the existing email path. Disable the flag if
Google configuration or hosted verification is not complete.

### Optional email/password sign-in and owner invitation/recovery

Password authentication is independently **off by default**. Keep the existing
Supabase owner UUID/email and magic-link mode, enable the email Auth provider,
ensure email confirmation is required, and keep public signups and anonymous
sign-in disabled. There is no public registration API or additional user
admission in this release.

1. In Supabase Auth URL configuration, allowlist the exact
   `https://<app-host>/api/auth/password/callback` (no wildcard).
   Keep the existing Site URL and the default magic-link and recovery
   templates. The default recovery template uses the provider's confirmation
   link; no custom template is required for owner password reset.
2. On the **web** service only, set `JUJU_PASSWORD_AUTH_ENABLED=1` and
   `JUJU_PASSWORD_RECOVERY_REDIRECT_URL` to that exact HTTPS callback.
   The frontend then shows email/password, email-link sign-in and a reset or
   initial-password setup option. There is no app-side password store.
3. For an already provisioned owner, choose the reset/setup option, open the
   link **in the same browser** used to request it (PKCE verifier cookie lasts
   one hour; returned authorization code is short-lived), and choose a
   password of at least 12 characters. The server exchanges the one-use code,
   verifies the pinned confirmed Supabase identity and updates the password.
   No provider tokens are sent to or persisted by the web UI during recovery.
   An admin-issued invite for the pre-provisioned owner also supports the
   default implicit invite link. Its access token is held only in component
   memory after the fragment is removed; the backend verifies the same pinned
   UUID and confirmed email before accepting the password.
4. Password changes rotate the durable Juju session generation stored as a
   small private snapshot before mutating the provider password; existing Juju
   cookies no longer authorize requests. The current cookie is also cleared.
   Enabling password authentication intentionally requires a fresh sign-in
   once, since old staging cookies lack a generation. If you roll back by
   disabling the password flag, simultaneously rotate `JUJU_AUTH_SECRET`
   to prevent a pre-activation cookie from becoming valid again.
   Generation checks add one narrow DB read per authenticated request; watch
   database latency and bandwidth before beta expansion.
5. Use an owner iPhone to verify successful login, a wrong password, reset
   mail and callback, expired/reused link, email-link fallback, logout, and
   old-cookie rejection. Google requires the separate provider configuration
   above. No successful mock test proves hosted email delivery or OAuth.

The Supabase built-in SMTP service is restricted to organization members and
has a low sending limit; configure approved custom SMTP before inviting
external testers. Verify provider rate limits, CAPTCHA/bot protection,
password strength/leaked-password policy, account lifecycle, per-user
authorization, independent settings and session revocation before widening
admission. For admin-invited external testers, implement and test an explicit
allowlist of immutable account IDs and account-scoped access instead of
replacing the pinned owner with an arbitrary email match. Do not invite
additional users or enable public signups merely by setting these flags.

References: Supabase password flow
https://supabase.com/docs/guides/auth/passwords and PKCE
https://supabase.com/docs/guides/auth/sessions/pkce-flow .
