"""Fail-closed PostgreSQL target for standalone web, worker and staging import.

Juju uses direct SQL, not Supabase's browser-facing Data API. A dedicated,
pre-existing schema is required; neither app role creates or falls back to public.
"""
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SCHEMA = re.compile(r'juju_(?:staging|prod)_[a-z0-9_]{1,45}\Z')
LOOPBACK = {'localhost', '127.0.0.1', '::1'}
ALLOWED_QUERY = {'sslmode', 'sslrootcert', 'sslcert', 'sslkey', 'connect_timeout', 'application_name'}


def scoped_url(raw, schema, *, isolated_test=False):
    """Validate explicit DSN without logging any credentials or libpq details."""
    if not raw or not SCHEMA.fullmatch(schema or ''):
        raise ValueError('An explicit juju_staging_* or juju_prod_* schema is required.')
    try:
        parts = urlsplit(raw)
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
        query = dict(pairs)
        port = parts.port
    except ValueError:
        raise ValueError('Invalid PostgreSQL target.') from None
    if (parts.scheme not in ('postgres', 'postgresql') or not parts.hostname or
            not re.fullmatch(r'[a-zA-Z0-9.:-]+', parts.hostname) or not parts.username or
            not parts.path.strip('/') or parts.fragment or port == 6543):
        raise ValueError('Explicit PostgreSQL TCP host, user, database and session port required.')
    if len(query) != len(pairs) or not set(query) <= ALLOWED_QUERY:
        raise ValueError('Unexpected or conflicting DSN options.')
    if any(os.getenv(k) for k in ('PGHOSTADDR', 'PGSERVICE', 'PGSERVICEFILE', 'PGOPTIONS')):
        raise ValueError('Conflicting libpq environment override.')
    if query.get('sslmode') != 'verify-full' and not (
        isolated_test and parts.hostname.lower() in LOOPBACK and query.get('sslmode') == 'disable'
    ):
        raise ValueError('Standalone PostgreSQL requires sslmode=verify-full.')
    try:
        timeout = int(query.get('connect_timeout', '5'))
    except (ValueError, TypeError):
        raise ValueError('Invalid database connection timeout.') from None
    if not 2 <= timeout <= 15:
        raise ValueError('Database connection timeout must be 2–15 seconds.')
    query['connect_timeout'] = str(timeout)
    query['gssencmode'] = 'disable'
    return urlunsplit(('postgresql', parts.netloc, parts.path, urlencode(query), ''))


def configure_connection(conn, schema, *, tls_required=True):
    """Pin every SQL session to the exact private schema; deny API access."""
    if not SCHEMA.fullmatch(schema or ''):
        raise ValueError('Invalid private database schema.')
    if tls_required and not conn.execute(
        'SELECT ssl FROM pg_catalog.pg_stat_ssl WHERE pid=pg_catalog.pg_backend_pid()'
    ).fetchone()[0]:
        raise ValueError('Database connection must use verified TLS.')
    conn.execute("SELECT pg_catalog.set_config('statement_timeout','15000',false)")
    conn.execute("SELECT pg_catalog.set_config('lock_timeout','5000',false)")
    # Explicit pg_temp last; never resolve application tables in public.
    conn.execute("SELECT pg_catalog.set_config('search_path', %s, false)", (schema + ',pg_catalog,pg_temp',))
    if conn.execute('SELECT pg_catalog.current_schema()').fetchone()[0] != schema:
        raise ValueError('Pre-existing private database schema is missing or inaccessible.')
    exposure = conn.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_namespace n
            CROSS JOIN LATERAL pg_catalog.aclexplode(
                coalesce(n.nspacl, pg_catalog.acldefault('n', n.nspowner))) a
            WHERE n.nspname=%s AND a.grantee=0
              AND a.privilege_type IN ('USAGE','CREATE')
        ) OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_namespace n CROSS JOIN pg_catalog.pg_roles r
            WHERE n.nspname=%s AND r.rolname IN ('anon','authenticated','service_role','authenticator')
              AND (pg_catalog.has_schema_privilege(r.oid,n.oid,'USAGE')
                   OR pg_catalog.has_schema_privilege(r.oid,n.oid,'CREATE'))
        )
    """, (schema, schema)).fetchone()[0]
    if exposure:
        raise ValueError('Private database schema grants access to a public/API role.')


APP_TABLES = ('schema_migrations','usage','snapshots','pregame_briefings',
              'provider_control','provider_claims','ai_budget_control','ai_research_claims','users',
              'personal_chat','push_subscriptions','push_receipts')


def _table_state(db, schema):
    """Reject unexpected ownership and direct grants even in a private schema."""
    rows = db.execute("""
        SELECT c.relname,c.relkind,c.relrowsecurity,c.relforcerowsecurity,
               pg_catalog.pg_get_userbyid(c.relowner)=current_user,
               EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
                   coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
                   WHERE a.grantee=0),
               EXISTS (SELECT 1 FROM pg_catalog.pg_roles r
                   WHERE r.rolname IN ('anon','authenticated','service_role','authenticator')
                   AND pg_catalog.has_table_privilege(r.oid,c.oid,
                       'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=%s AND c.relname=ANY(%s::text[])
    """, (schema,list(APP_TABLES))).fetchall()
    found = {r[0]:r[1:] for r in rows}
    for table in APP_TABLES:
        if table not in found:
            raise ValueError('Application table missing; run owner migration first.')
        kind,rls,force,owner,public,api = found[table]
        if kind!='r' or force or not owner or public or api:
            raise ValueError('Unexpected table ownership, forced RLS or public/API grants.')
    return found


def verify_tables(db,schema):
    """Read-only check; never attempts to repair tables on an HTTP probe."""
    if not all(r[1] for r in _table_state(db,schema).values()):
        raise ValueError('Application RLS setup incomplete; run owner migration.')


def protect_tables(db,schema):
    """Run during startup using the application owner, not the control-plane role."""
    from psycopg import sql
    for table,row in _table_state(db,schema).items():
        if not row[1]:
            db.execute(sql.SQL('ALTER TABLE {}.{} ENABLE ROW LEVEL SECURITY').format(
                sql.Identifier(schema),sql.Identifier(table)))
    verify_tables(db,schema)
