"""Standalone startup checks; never call a data provider or print secrets."""
import os
import sys

from .store import open_store
from .email_auth import configuration as email_configuration, google_redirect, password_redirect
from .runtime_policy import validate_acquisition_policy, worker_execution

PROVIDER_KEYS = ('ODDS_API_KEY', 'OPENAI_API_KEY', 'JUJU_LLM_API_KEY', 'CFBD_API_KEY', 'JUJU_ALERT_WEBHOOK')
OWNER_KEYS = ('JUJU_OWNER_PASSWORD', 'JUJU_AUTH_SECRET', 'JUJU_RESEARCH_SERVICE_TOKEN', 'JUJU_GATEWAY_SECRET', 'CRON_SECRET',
              'JUJU_SUPABASE_URL', 'JUJU_SUPABASE_PUBLISHABLE_KEY', 'JUJU_SUPABASE_OWNER_EMAIL', 'JUJU_SUPABASE_OWNER_ID',
              'JUJU_GOOGLE_REDIRECT_URL', 'JUJU_GOOGLE_OAUTH_ENABLED',
              'JUJU_PASSWORD_AUTH_ENABLED', 'JUJU_PASSWORD_RECOVERY_REDIRECT_URL')


def validate_environment():
    role = os.getenv('JUJU_RUNTIME_ROLE')
    if role not in ('web', 'worker'):
        raise ValueError('Set JUJU_RUNTIME_ROLE to web or worker explicitly.')
    auth_mode = os.getenv('JUJU_AUTH_MODE')
    if auth_mode not in ('local', 'supabase_otp') or os.getenv('JUJU_COOKIE_SECURE') != '1':
        raise ValueError('Standalone requires local authentication and secure cookies.')
    for key in ('JUJU_SAMPLE_DATA', 'JUJU_HOSTED_WORKER', 'RESEARCH_ALLOW_LOOPBACK_DEV', 'JUJU_TRUSTED_GATEWAY'):
        if os.getenv(key, '0') != '0':
            raise ValueError(f'{key} must be disabled in standalone.')
    schema = os.getenv('JUJU_DB_SCHEMA', '')
    if not schema:
        raise ValueError('Set JUJU_DB_SCHEMA to an existing private schema.')
    validate_acquisition_policy(role, schema)
    if role == 'web':
        if any(os.getenv(key) for key in PROVIDER_KEYS):
            raise ValueError('Provider credentials must not be present in the web service.')
        if len(os.getenv('JUJU_AUTH_SECRET', '').strip()) < 32 or (
                auth_mode == 'local' and not os.getenv('JUJU_OWNER_PASSWORD')) or (
                auth_mode == 'supabase_otp' and not email_configuration()):
            raise ValueError('Web requires owner credentials and a sufficiently long session secret.')
        if os.getenv('JUJU_GOOGLE_OAUTH_ENABLED') == '1' and not google_redirect():
            raise ValueError('Google OAuth requires an exact HTTPS callback and owner-only Supabase Auth.')
        if os.getenv('JUJU_PASSWORD_AUTH_ENABLED') == '1' and not password_redirect():
            raise ValueError('Password Auth requires an exact HTTPS recovery callback and owner-only Supabase Auth.')
    elif any(os.getenv(key) for key in OWNER_KEYS):
        raise ValueError('Owner authentication credentials must not be present in the worker.')
    if role == 'worker':
        try:
            interval = int(os.getenv('JUJU_WORKER_INTERVAL', '300'))
        except ValueError:
            interval = 0
        execution = worker_execution()
        if execution not in ('continuous', 'cron') or not (300 if execution == 'cron' else 30) <= interval <= 3600:
            raise ValueError('Worker execution mode or cadence is invalid.')
    return role


def preflight():
    role = validate_environment()
    store = open_store()
    store.check_ready()
    return role


def main():
    try:
        role = preflight()
    except Exception:
        # Errors may contain connection details. Keep credentials out of host logs.
        print('Standalone startup refused. Check role, private schema, TLS, credential separation and holds.', file=sys.stderr)
        return 1
    print(f'Standalone {role} preflight passed; private database available.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
