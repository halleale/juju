"""Single-worker provider boundary. No platform identity or secret presence activates it."""
import os
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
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


# A status request followed by a paid request should never straddle a
# known billing boundary. Leave room for both ten-second HTTP timeouts.
BOUNDARY_GUARD = timedelta(seconds=30)
ROLLOVER_CLOCK_SKEW = timedelta(seconds=1)
ODDS_PLAN_LIMIT = 20000


def _period_bounds(value):
    try:
        start_text, end_text = value.split('/')
        start = datetime.fromisoformat(start_text.replace('Z', '+00:00'))
        end = datetime.fromisoformat(end_text.replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            return None
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    except (ValueError, AttributeError, TypeError):
        return None


def period_contains(value, now):
    """Provider billing period is an explicit UTC half-open interval."""
    bounds = _period_bounds(value)
    return bool(bounds and now.tzinfo and bounds[0] <= now < bounds[1])


def _month_start(now):
    return now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _month_after(now):
    return now.replace(year=now.year + (now.month == 12), month=(now.month % 12) + 1)


def _period_text(start, end):
    return '/'.join(t.isoformat().replace('+00:00', 'Z') for t in (start, end))


def _next_month_period(value, now):
    """Only the immediately adjacent documented UTC monthly reset qualifies.

    An initial partial month is supported; custom billing periods, missed
    months, malformed bounds and future periods require operator review.
    """
    bounds = _period_bounds(value)
    if not bounds or not now.tzinfo:
        return None
    start, end = bounds
    month = _month_start(now)
    if end != month or _month_after(_month_start(start)) != end:
        return None
    return _period_text(month, _month_after(month))


def _control_lock(db):
    db.execute('SELECT pg_advisory_xact_lock(87236402)')


def _numbers(headers):
    values = {key.lower(): value for key, value in headers.items()}
    return tuple(int(values[key]) for key in
                 ('x-requests-used', 'x-requests-remaining', 'x-requests-last'))


def _rollover_observation(headers, expected, limit, checked, received, period):
    """Fresh provider evidence, not a local clock-only assumption of zero."""
    values = {key.lower(): value for key, value in headers.items()}
    # A known nonzero debit alone is sufficient to hold, even when other
    # fields are absent or malformed.
    last = int(values['x-requests-last'])
    if last > 0:
        result = {'observedDebit': last}
        try:
            used, remaining, _ = _numbers(headers)
            result.update(observedUsed=used, observedRemaining=remaining)
        except (KeyError, TypeError, ValueError):
            pass
        return 'unexpected_debit', result
    used, remaining, last = _numbers(headers)
    result = dict(observedUsed=used, observedRemaining=remaining, observedDebit=last)
    if min(used, remaining, last) < 0:
        return 'unverified', result
    if used + remaining != limit:
        return 'plan_mismatch', result
    try:
        observed = parsedate_to_datetime(values['date'])
        if observed.tzinfo is None:
            return 'unverified', result
        observed = observed.astimezone(timezone.utc)
        age = int(values.get('age', '0'))
    except (KeyError, TypeError, ValueError, OverflowError):
        return 'unverified', result
    result.update(providerDate=observed.isoformat(), cacheAgeSeconds=age)
    if (age != 0 or not period_contains(period, observed)
            or not period_contains(period, received) or received < checked
            or observed < checked - ROLLOVER_CLOCK_SKEW
            or observed > received + ROLLOVER_CLOCK_SKEW):
        return 'stale_observation', result
    # The headers don't identify a billing period. A fresh lower counter
    # after the known boundary is essential, including for nonzero baselines.
    if not 0 <= used < expected:
        return 'ambiguous_reset', result
    return 'verified_reset', result


def ensure_odds_period(client):
    """Automatically roll over only with a fresh, zero-debit provider receipt.

    Runs inside the exclusive worker cycle. The control row is locked and the
    audit snapshot and compare-and-set update commit together. All historical
    claims, usage, and reconciliation snapshots remain unchanged. A reported
    unexpected debit permanently holds collection for operator review.
    """
    from .providers import ProviderError, request
    store = client.store
    if (client.transport is not request or not live_worker() or
            store.backend != 'postgres' or not worker_owns_cycle()):
        raise BudgetExceeded('Quota rollover requires the exclusive standalone worker.')
    now = client.clock().astimezone(timezone.utc)
    reason = None
    with store.connect() as db:
        _control_lock(db)
        row = db.execute("SELECT state, expected_used, quota_limit, period FROM provider_control WHERE provider='odds' FOR UPDATE").fetchone()
        if not row or row[0] != 'enabled':
            raise BudgetExceeded('Shared Odds API control has not been reconciled for this period.')
        state, expected, limit, old_period = row
        if period_contains(old_period, now):
            return
        new_period = _next_month_period(old_period, now)
        if not new_period or limit != ODDS_PLAN_LIMIT or not 0 <= expected <= limit:
            raise BudgetExceeded('Odds API rollover requires operator verification of the billing period and plan.')
        if db.execute("SELECT 1 FROM provider_claims WHERE provider='odds' AND state='pending' LIMIT 1").fetchone():
            raise BudgetExceeded('Unreconciled provider request; quota rollover is held.')
        key = os.getenv('ODDS_API_KEY')
        if not key:
            raise BudgetExceeded('Odds API quota rollover cannot verify provider status.')
        audit = {'previousPeriod': old_period, 'previousExpectedUsed': expected,
                 'newPeriod': new_period, 'quotaLimit': limit, 'checkedAt': now.isoformat()}
        try:
            with _transport_scope():
                _, headers = request(quota_status_url(key), {'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})
            received = client.clock().astimezone(timezone.utc)
            status, observation = _rollover_observation(headers, expected, limit, now, received, new_period)
            audit.update(observation)
        except (ProviderError, KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            status = 'unverified'
            received = client.clock().astimezone(timezone.utc)
        audit['receivedAt'] = received.isoformat()
        audit['status'] = status
        if status == 'verified_reset':
            # Retain the old control evidence in append-only history. The
            # source of truth for the new month's starting usage is the
            # observed count, which may legitimately be greater than zero.
            changed = db.execute("UPDATE provider_control SET expected_used=%s, period=%s WHERE provider='odds' AND state=%s AND expected_used=%s AND quota_limit=%s AND period=%s",
                                 (audit['observedUsed'], new_period, state, expected, limit, old_period))
            if changed.rowcount != 1:
                raise BudgetExceeded('Odds API control changed during quota rollover; no rollover committed.')
            audit['status'] = 'rolled_over'
        else:
            reason = 'Odds API quota rollover held: ' + status.replace('_', ' ') + '.'
            if status == 'unexpected_debit':
                # This was documented as a free request. Never allow later
                # fresh status responses to erase an unexpected debit.
                db.execute("INSERT INTO provider_claims(claim_id,provider,target,at,reserved,state) VALUES(%s,%s,%s,%s,%s,%s)",
                           ('odds:quota-rollover:' + new_period, 'odds', 'quota-rollover-status',
                            now.isoformat(), 0, 'pending'))
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(%s,%s,%s,%s)',
                   ('provider-quota-rollover', new_period, received.isoformat(), json.dumps(audit, sort_keys=True)))
    # Raise after the transaction so failed proof and unexpected debit evidence
    # are retained without modifying the reconciled provider control row.
    if reason:
        raise BudgetExceeded(reason)


def _require_dispatch_window(value, now):
    bounds = _period_bounds(value)
    if not bounds or not period_contains(value, now) or bounds[1] - now <= BOUNDARY_GUARD:
        raise BudgetExceeded('Odds API collection is held near the billing period boundary.')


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
    # An existing reconciled row may advance only on verified reset evidence.
    # A missing/disabled row is never seeded or enabled automatically.
    ensure_odds_period(client)
    now = client.clock().astimezone(timezone.utc)
    with store.connect() as db:
        _control_lock(db)
        row = db.execute("SELECT state, expected_used, quota_limit, period FROM provider_control WHERE provider='odds'").fetchone()
        if not row or row[0] != 'enabled' or not period_contains(row[3], now):
            raise BudgetExceeded('Shared Odds API control has not been reconciled for this period.')
        if db.execute("SELECT 1 FROM provider_claims WHERE provider='odds' AND state='pending' LIMIT 1").fetchone():
            raise BudgetExceeded('Unreconciled provider request; all further collection held.')
        billing_period = row[3]
        _require_dispatch_window(billing_period, now)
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
        _require_dispatch_window(billing_period, client.clock().astimezone(timezone.utc))
        _, quota = request(quota_status_url(environ['ODDS_API_KEY']))
        used, remaining, last = _numbers(quota)
        if used != expected or remaining + used != limit or last != 0:
            raise BudgetExceeded('External Odds API usage differs from the reconciled ledger.')
        _require_dispatch_window(billing_period, client.clock().astimezone(timezone.utc))
        if credits:
            body, receipt = send()
            after, remaining, debit = _numbers(receipt)
            if debit < 0 or debit > credits or after != expected + debit or after + remaining != limit:
                raise BudgetExceeded('Provider debit could not be reconciled.')
        else:
            # For /events and free quota status: verify actual debit from endpoint too.
            if target == 'quota-status':
                body, receipt, after, debit = b'', quota, used, 0
            else:
                body, receipt = send()
                after, remaining, debit = _numbers(receipt)
                if debit != 0 or after != expected or after + remaining != limit:
                    raise BudgetExceeded('Unexpected free endpoint debit.')
    # A request crossing the boundary is ambiguous even if its quota headers
    # happen to match. Preserve the pending claim rather than guessing.
    if not period_contains(billing_period, client.clock().astimezone(timezone.utc)):
        raise BudgetExceeded('Odds API request crossed the billing period boundary; reconciliation is required.')
    with store.connect() as db:
        _control_lock(db)
        # Keep the original period/counter pinned while completing the claim.
        # A concurrent operator change must not overwrite a new period.
        if not period_contains(billing_period, client.clock().astimezone(timezone.utc)):
            raise BudgetExceeded('Odds API request crossed the billing period boundary; reconciliation is required.')
        changed = db.execute("UPDATE provider_control SET expected_used=%s WHERE provider='odds' AND state='enabled' AND expected_used=%s AND quota_limit=%s AND period=%s",
                             (after, expected, limit, billing_period))
        if changed.rowcount != 1:
            raise BudgetExceeded('Odds API control changed during request; reconciliation is required.')
        finished = db.execute("UPDATE provider_claims SET state='complete', actual=%s WHERE claim_id=%s AND state='pending'", (debit, claim))
        if finished.rowcount != 1:
            raise BudgetExceeded('Odds API claim changed during request; reconciliation is required.')
    return body, receipt
