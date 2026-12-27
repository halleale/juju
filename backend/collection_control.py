"""Single-worker provider boundary. No platform identity or secret presence activates it."""
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import local
from urllib.parse import urlsplit, urlencode

from .store import BudgetExceeded

_scope = local()


def quota_status_url(key):
    # Same URL-encoded query parameter contract as the odds and scores endpoints.
    return 'https://api.the-odds-api.com/v4/sports/?' + urlencode({'apiKey': key})


def runtime_role():
    return os.getenv('JUJU_RUNTIME_ROLE', 'web').strip()


def live_worker():
    if runtime_role() != 'worker' or os.getenv('JUJU_LIVE_COLLECTION', '0') != '1':
        return False
    schema = os.getenv('JUJU_DB_SCHEMA', '')
    if schema:
        from .runtime_policy import validate_acquisition_policy
        try:
            validate_acquisition_policy(runtime_role(), schema)
        except ValueError:
            return False
    return True


@contextmanager
def worker_cycle(store):
    if not live_worker() or store.backend != 'postgres':
        raise BudgetExceeded('Live collection requires an enabled standalone worker and PostgreSQL.')
    with store.connect() as db:
        acquired = db.execute('SELECT pg_try_advisory_lock(87236403)').fetchone()[0]
        if not acquired:
            raise BudgetExceeded('Another worker owns the shared collection cycle.')
        _scope.worker = True
        try:
            yield
        finally:
            _scope.worker = False
            db.execute('SELECT pg_advisory_unlock(87236403)')


def worker_owns_cycle():
    return bool(getattr(_scope, 'worker', False))


def allow_external_transport(url):
    """Last-mile protection even if a legacy caller calls the default transport."""
    host = urlsplit(url).hostname
    if host in {'api.the-odds-api.com', 'api.collegefootballdata.com'} and not getattr(_scope, 'provider', False):
        raise BudgetExceeded('Provider collection is held outside the controlled worker.')


@contextmanager
def _transport_scope():
    _scope.provider = True
    try:
        yield
    finally:
        _scope.provider = False


def period_contains(value, now):
    """Provider billing period is an explicit UTC half-open interval, not a calendar month."""
    try:
        start_text, end_text = value.split('/')
        start = datetime.fromisoformat(start_text.replace('Z', '+00:00'))
        end = datetime.fromisoformat(end_text.replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            return False
        return start <= now < end
    except (ValueError, AttributeError, TypeError):
        return False


def _control_lock(db):
    db.execute('SELECT pg_advisory_xact_lock(87236402)')


def diagnose_held_quota(client):
    """Observe the fixed, documented free status endpoint while a zero-credit
    status claim is held. Never resolve a claim, change a ledger, or request odds.
    A paid or otherwise ambiguous pending operation is not eligible.
    """
    from .providers import ProviderError, request, timestamp
    store = client.store
    if (client.transport is not request or not live_worker() or
            store.backend != 'postgres' or not worker_owns_cycle()):
        return None
    now = client.clock().astimezone(timezone.utc)
    with store.connect() as db:
        _control_lock(db)
        row = db.execute("SELECT state, expected_used, quota_limit, period FROM provider_control WHERE provider='odds'").fetchone()
        pending = db.execute("SELECT claim_id,target,reserved FROM provider_claims WHERE provider='odds' AND state='pending' LIMIT 2").fetchall()
    if (not row or row[0] != 'enabled' or not period_contains(row[3], now)
            or len(pending) != 1 or pending[0][1:] != ('quota-status', 0)):
        return None
    expected, limit = row[1:3]
    if not 0 <= expected <= limit <= 20000:
        return None
    claim = pending[0][0]
    prior = store.latest('provider-quota-diagnostic', claim)
    if prior:
        observed = timestamp(prior['ingestedAt'])
        if (prior['data'].get('status') == 'unexpected_debit' or
                (observed and (now - observed).total_seconds() < 1800)):
            return prior['data']
    key = os.getenv('ODDS_API_KEY')
    if not key:
        return None
    result = {'claimId': claim, 'expectedUsed': expected, 'expectedLimit': limit,
              'checkedAt': now.isoformat(), 'paidCollectionHeld': True}
    try:
        with _transport_scope():
            _, headers = request(quota_status_url(key))
        values = {k.lower(): v for k, v in headers.items()}
        used, remaining, last = (int(values[k]) for k in
                                 ('x-requests-used', 'x-requests-remaining', 'x-requests-last'))
        if min(used, remaining, last) < 0:
            raise ValueError('Negative provider quota.')
        result.update(observedUsed=used, observedRemaining=remaining, observedDebit=last)
        if last != 0:
            result['status'] = 'unexpected_debit'
        elif used != expected or used + remaining != limit:
            result['status'] = 'mismatch'
        else:
            result['status'] = 'matches_ledger'
    except (ProviderError, KeyError, ValueError, TypeError, OSError):
        result['status'] = 'unverified'
    store.save('provider-quota-diagnostic', claim, result, client.clock())
    return result


def controlled_odds(client, url, target, credits, headers=None):
    """Persist a claim before I/O, serialize all provider requests, fail closed on
    debit mismatch or crash. A pending claim requires human reconciliation.
    Injected offline transports never use the real HTTP boundary.
    """
    from .providers import request
    transport = client.transport
    def send():
        return transport(url, headers) if headers is not None else transport(url)
    if transport is not request:
        return send()
    store = client.store
    if not live_worker() or store.backend != 'postgres' or not getattr(_scope, 'worker', False):
        raise BudgetExceeded('Live collection requires exclusive standalone worker ownership.')
    now = client.clock().astimezone(timezone.utc)
    # The control row is never seeded automatically. Only a reconciled operator
    # may provision expected usage and plan period after old collectors stop.
    with store.connect() as db:
        _control_lock(db)
        row = db.execute("SELECT state, expected_used, quota_limit, period FROM provider_control WHERE provider='odds'").fetchone()
        if not row or row[0] != 'enabled' or not period_contains(row[3], now):
            raise BudgetExceeded('Shared Odds API control has not been reconciled for this period.')
        if db.execute("SELECT 1 FROM provider_claims WHERE provider='odds' AND state='pending' LIMIT 1").fetchone():
            raise BudgetExceeded('Unreconciled provider request; all further collection held.')
        expected, limit = row[1], row[2]
        if not 0 <= expected <= limit <= 20000 or expected + credits > limit - 500:
            raise BudgetExceeded('Provider quota reserve would be breached.')
        slot = now.strftime('%Y-%m-%dT%H:%M')
        claim = f'odds:{target}:{slot}'
        if db.execute('SELECT 1 FROM provider_claims WHERE claim_id=%s', (claim,)).fetchone():
            raise BudgetExceeded('Provider target already attempted in this slot.')
        db.execute('INSERT INTO provider_claims(claim_id,provider,target,at,reserved,state) VALUES(%s,%s,%s,%s,%s,%s)',
                   (claim, 'odds', target, now.isoformat(), credits, 'pending'))
    # A free status request verifies the externally shared usage BEFORE the paid
    # call. This uses the same claim; any ambiguity keeps it pending.
    with _transport_scope():
        from os import environ
        _, quota = request(quota_status_url(environ['ODDS_API_KEY']))
        def numbers(values):
            q = {k.lower(): v for k, v in values.items()}
            return tuple(int(q[k]) for k in ('x-requests-used','x-requests-remaining','x-requests-last'))
        used, remaining, last = numbers(quota)
        if used != expected or remaining + used != limit or last != 0:
            raise BudgetExceeded('External Odds API usage differs from the reconciled ledger.')
        if credits:
            body, receipt = send()
            after, remaining, debit = numbers(receipt)
            if debit < 0 or debit > credits or after != expected + debit or after + remaining != limit:
                raise BudgetExceeded('Provider debit could not be reconciled.')
        else:
            # For /events and free quota status: verify actual debit from endpoint too.
            if target == 'quota-status':
                body, receipt, after, debit = b'', quota, used, 0
            else:
                body, receipt = send()
                after, remaining, debit = numbers(receipt)
                if debit != 0 or after != expected or after + remaining != limit:
                    raise BudgetExceeded('Unexpected free endpoint debit.')
    with store.connect() as db:
        _control_lock(db)
        db.execute("UPDATE provider_claims SET state='complete', actual=%s WHERE claim_id=%s AND state='pending'", (debit, claim))
        db.execute("UPDATE provider_control SET expected_used=%s WHERE provider='odds'", (after,))
    return body, receipt
