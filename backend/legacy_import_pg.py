"""Explicit staging PostgreSQL migration. No default/ambient DSN or provider activation."""
import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .legacy_import import run
from .store import Store, advisory_lock_key
from .private_database import scoped_url, configure_connection

SCHEMA = re.compile(r'juju_staging_[a-z0-9_]{1,45}\Z')
LOOPBACK = {'localhost', '127.0.0.1', '::1'}
ALLOWED_QUERY = {'sslmode','sslrootcert','sslcert','sslkey','connect_timeout','application_name'}
WORKER_LOCK = 87236403


def scoped_staging_url(raw, schema):
    """Reject service/host/options overrides and require TLS identity externally."""
    if not raw or not SCHEMA.fullmatch(schema or ''):
        raise ValueError('Explicit staging URL and juju_staging_* schema required.')
    parts=urlsplit(raw)
    if (parts.scheme not in ('postgres','postgresql') or not parts.hostname or
            not re.fullmatch(r'[a-zA-Z0-9.:-]+',parts.hostname) or not parts.username or not parts.path.strip('/') or parts.fragment):
        raise ValueError('Staging target requires a single explicit PostgreSQL TCP host, user and database.')
    pairs=parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
    query=dict(pairs)
    if len(query)!=len(pairs) or not set(query)<=ALLOWED_QUERY:
        raise ValueError('Unexpected or conflicting DSN options.')
    if parts.hostname.lower() not in LOOPBACK and query.get('sslmode')!='verify-full':
        raise ValueError('External PostgreSQL staging requires sslmode=verify-full.')
    if parts.hostname.lower() in LOOPBACK and query.get('sslmode') not in ('disable','verify-full'):
        raise ValueError('Explicit loopback sslmode=disable or verify-full required.')
    query['options']='-csearch_path='+schema
    query['gssencmode']='disable'
    # The caller provides its own CA via sslrootcert or the standard libpq root.
    return urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),''))


def run_staging(source_root, schema, *, confirmed=False):
    if (not confirmed or os.getenv('JUJU_MIGRATION_MODE')!='staging' or
        os.getenv('JUJU_LIVE_COLLECTION')!='0' or os.getenv('JUJU_RUNTIME_ROLE','web')=='worker'):
        raise ValueError('Staging confirmation, explicit provider hold and non-worker runtime are required.')
    # libpq environment defaults must not redirect the explicit host or alter startup settings.
    if any(os.getenv(k) for k in ('PGHOSTADDR','PGSERVICE','PGSERVICEFILE','PGOPTIONS')):
        raise ValueError('Conflicting libpq environment override.')
    raw=os.getenv('JUJU_MIGRATION_DATABASE_URL')
    url=scoped_staging_url(raw,schema)
    # Preserve the legacy URL helper for callers; the private runtime and import
    # use the same guarded per-session schema selection instead of DSN options.
    local=urlsplit(raw).hostname.lower() in LOOPBACK
    url=scoped_url(raw,schema,isolated_test=local)
    import psycopg
    from psycopg import sql
    # Fail closed if a live or saved-data cycle already owns this DB. Retain
    # the identical lock order used by the worker through the import.
    with psycopg.connect(url,autocommit=True) as guard:
        configure_connection(guard,schema,tls_required=not local or dict(parse_qsl(urlsplit(raw).query)).get('sslmode') != 'disable')
        agent_lock=advisory_lock_key('agent')
        if not guard.execute('SELECT pg_try_advisory_lock(%s)',(agent_lock,)).fetchone()[0]:
            raise ValueError('Another research cycle currently owns the database.')
        if not guard.execute('SELECT pg_try_advisory_lock(%s)',(WORKER_LOCK,)).fetchone()[0]:
            guard.execute('SELECT pg_advisory_unlock(%s)',(agent_lock,))
            raise ValueError('Another collector currently owns the database.')
        try:
            # Refuse to initialize/write if an enabled or unresolved provider
            # ledger exists in the staging schema. Do not alter these ledgers.
            control=guard.execute('SELECT to_regclass(%s)',(schema+'.provider_control',)).fetchone()[0]
            claims=guard.execute('SELECT to_regclass(%s)',(schema+'.provider_claims',)).fetchone()[0]
            if control and guard.execute(sql.SQL("SELECT 1 FROM {}.provider_control WHERE state='enabled' LIMIT 1").format(sql.Identifier(schema))).fetchone():
                raise ValueError('Provider control is enabled; staging migration blocked.')
            if claims and guard.execute(sql.SQL("SELECT 1 FROM {}.provider_claims WHERE state='pending' LIMIT 1").format(sql.Identifier(schema))).fetchone():
                raise ValueError('Unresolved provider claim; staging migration blocked.')
            ai_control=guard.execute('SELECT to_regclass(%s)',(schema+'.ai_budget_control',)).fetchone()[0]
            ai_claims=guard.execute('SELECT to_regclass(%s)',(schema+'.ai_research_claims',)).fetchone()[0]
            if ai_control and guard.execute(sql.SQL("SELECT 1 FROM {}.ai_budget_control WHERE state='enabled' LIMIT 1").format(sql.Identifier(schema))).fetchone():
                raise ValueError('AI research control is enabled; staging migration blocked.')
            if ai_claims and guard.execute(sql.SQL("SELECT 1 FROM {}.ai_research_claims WHERE state IN ('pending','reserved') LIMIT 1").format(sql.Identifier(schema))).fetchone():
                raise ValueError('Unresolved AI research claim; staging migration blocked.')
            return run(Store(url=raw,private_schema=schema,isolated_test=local),source_root)
        finally:
            guard.execute('SELECT pg_advisory_unlock(%s)',(WORKER_LOCK,))
            guard.execute('SELECT pg_advisory_unlock(%s)',(agent_lock,))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-root',type=Path,required=True)
    p.add_argument('--schema',required=True,help='existing isolated juju_staging_* schema')
    p.add_argument('--confirm-staging',action='store_true',required=True)
    args=p.parse_args()
    try:
        result=run_staging(args.source_root,args.schema,confirmed=args.confirm_staging)
    except Exception:
        # No libpq connection detail, DSN, password or raw source record in CLI logs.
        p.exit(1,'Staging migration refused or failed; no success recorded. Verify explicit staging configuration, TLS, hold, source and schema.\n')
    print(json.dumps(result,sort_keys=True))

if __name__=='__main__':
    main()
