#!/usr/bin/env bash
# Disposable CI PostgreSQL only. Never accept a production DSN.
set -euo pipefail
: "${PG_CONTAINER:?GitHub Actions disposable postgres container ID required}"
umask 077
archive="$(mktemp)"
trap 'rm -f "$archive"' EXIT
docker exec "$PG_CONTAINER" createdb -U juju juju_backup_fixture
docker exec "$PG_CONTAINER" createdb -U juju juju_restore_fixture
docker exec "$PG_CONTAINER" psql -U juju -d juju_backup_fixture -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA juju_staging_backup_fixture'
python - <<'PY'
from backend.store import Store, utcnow
s=Store(url='postgresql://juju:juju@127.0.0.1:5432/juju_backup_fixture?sslmode=disable',private_schema='juju_staging_backup_fixture',isolated_test=True)
s.save('backup-test','fixture',{'marker':'restore-only'},utcnow())
s.check_ready()
PY
docker exec "$PG_CONTAINER" pg_dump -U juju -Fc --schema=juju_staging_backup_fixture juju_backup_fixture > "$archive"
docker exec -i "$PG_CONTAINER" pg_restore -U juju --exit-on-error --no-owner --no-acl -d juju_restore_fixture < "$archive"
python - <<'PY'
from backend.store import Store
s=Store(url='postgresql://juju:juju@127.0.0.1:5432/juju_restore_fixture?sslmode=disable',private_schema='juju_staging_backup_fixture',isolated_test=True,initialize=False)
s.check_ready()
assert s.latest('backup-test','fixture')['data']=={'marker':'restore-only'}
with s.connect() as c:
    assert c.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]==1
    for table in ('provider_claims','ai_research_claims','usage','personal_chat'):
        assert c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
print('Private schema and RLS restored; exact snapshot and empty paid claims verified.')
PY
