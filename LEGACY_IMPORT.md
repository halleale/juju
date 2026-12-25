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

The CLI supports isolated explicit SQLite staging only. The underlying
transaction is backend-dialect aware; PostgreSQL has not been tested and
production migration requires real database access, backups and collection hold.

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
