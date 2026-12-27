# Offline legacy data migration

This import is a one-way, append-only transfer from genuine prior Juju receipts.
It does not call a provider, create picks, infer outcomes, restore budget counters,
or change any production deployment. Run with an explicit staging SQLite file:

    python -m backend.legacy_import --source-root /path/to/recovered-data --target-sqlite /outside/source/staging.sqlite --apply

The five source databases are opened read-only. Full identity, schedule,
revision, situational evidence, artifact, and odds claim/raw response rows are
encoded in the `legacy-audit-v1` snapshot namespace with stable source primary
keys; raw bytes have their own SHA-256. Observed timestamps remain the exact
source times normalized to UTC; records without source observation time carry
sourceObservedAt=null (the snapshot storage timestamp is an explicit undated
sentinel, not an acquisition time). Existing conflicting archive identities
fail the entire transaction. Repeat imports of identical rows skip.

Native `nba-official-schedule` snapshots are projected only from complete
official card proofs with actual status; native `nba-official/injuries`
from matching verified raw PDF bytes and independently parsed rows. Older
projections never supersede newer existing native snapshots. Archived odds
are deliberately not imported as live odds because legacy expiry/identity
and normalized receipt contracts differ; their original bodies, hashes,
quota receipts, and matching identities remain retrievable for a separately
validated historical adapter. Legacy NFL/CBB schedules and situational
evidence remain losslessly archived; native app views still require a
reviewed source adapter, no synthetic odds or agent decisions are inserted.

The original CLI supports isolated explicit SQLite staging. The separate
PostgreSQL staging entrypoint below is tested in CI with synthetic fixtures;
production migration still requires actual database access, backups and holds.

### Schedule-only API read adapter

`backend.legacy_schedule.upcoming_schedule(db, league, now, native_rows=visible)`
returns read-only Game-shaped rows only when the most recent independent
slate has complete verified coverage, zero exclusions, exact source/event
and aggregate digests, and observation age strictly under 12 hours. Only
upcoming games through seven calendar days ahead in ET are included. Native
deduplication requires exact league/home/away/kickoff and a unique native
event id verified by archived provider identity or the canonical source id.
Otherwise the stable canonical source event id is retained with no offers,
pick, confidence, or model assessment.

Integrate after native composition, not through compose_decision:
```python
visible = [compose_decision(db,row,now,slate_rows=raw) for row in raw]
visible += upcoming_schedule(db,name,now,native_rows=visible)
```
Use `schedule_game(db,league,event_id,now)` only after native game lookup
misses. Keep schedule-only rows out of native research/market coverage metrics
and show 'Not evaluated' rather than PASS. UI should separately indicate an
unavailable/stale schedule when no verified result exists, never imply there
are no games. Expired/partial slate does not fall back to stale data. This
adapter does not itself refresh schedules; standalone worker needs independently
verified schedule capture using the same contract.

### Explicit staging PostgreSQL migration

A separate executable is available for an existing isolated staging schema,
not public or a production database. The operator must provision an empty
`juju_staging_*` schema in the dedicated staging database and stop both the
web-triggered refresh paths and the standalone worker before transfer. Set
`JUJU_MIGRATION_DATABASE_URL` securely via the staging secret manager to the
explicit PostgreSQL TCP URL (external host requires `sslmode=verify-full`
and a trusted CA; verified SSL is checked at connection). Do not place
credentials in scripts or shell command arguments. Nothing uses ambient
`DATABASE_URL`. The migration process must have the provider hold set:

    JUJU_MIGRATION_MODE=staging JUJU_RUNTIME_ROLE=web JUJU_LIVE_COLLECTION=0 \
      python -m backend.legacy_import_pg --source-root /path/to/recovered-data \
      --schema juju_staging_import1 --confirm-staging

The private schema must preexist with no grants to PUBLIC or Supabase API roles. Use the same schema as standalone JUJU_DB_SCHEMA. The command does not create a database/schema or change the public schema; it enables RLS on Juju tables in that private schema. It acquires the shared research-cycle and live-worker advisory locks in
worker order, refuses active or unresolved provider and AI controls, and
does not mutate quotas, claims, or keys. Source rows are validated before
one atomic data transaction. Schema initialization is separate and may
create empty staging tables even if a later source validation fails. Only
identical immutable rows deduplicate. The CLI suppresses connection details
and aborts on any error, so credentials are not printed.

CI-only PostgreSQL tests use `JUJU_TEST_DATABASE_URL` (a dedicated test
database; no real sources or account keys), create and remove unique
`juju_staging_*` schemas, and test exact synthetic archive/native counts,
repeat import, rollback of conflicts, and shared worker lock exclusion.
Locally these tests skip when that test URL is absent. No production
migration or actual PostgreSQL user-data import is implied by this feature.
