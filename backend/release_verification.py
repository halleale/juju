"""Read-only acceptance checks for a deliberately held staging rollout."""
import os
import re

from .operational_status import recurring_interval, worker_health
from .providers import timestamp
from .runtime_preflight import validate_environment
from .runtime_policy import PILOT_CADENCE, PILOT_DAILY_MAX, PILOT_MONTHLY_MAX


def valid_revision(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[a-f0-9]{40}', value))


def release_revision():
    """Use Railway's Git-trigger revision or an explicit revision for other hosts.

    Do not accept an abbreviated SHA, a branch name, or conflicting values.
    """
    values = [os.getenv(key, '').strip().lower()
              for key in ('RAILWAY_GIT_COMMIT_SHA', 'JUJU_RELEASE_SHA')]
    present = [value for value in values if value]
    if not present or not all(valid_revision(value) for value in present) or len(set(present)) != 1:
        return None
    return present[0]


def record_worker_receipt(store, receipt, now):
    # Only non-secret, validated release identity and acquisition flags.
    receipt = dict(receipt, releaseSha=release_revision(),
                   liveCollection=os.getenv('JUJU_LIVE_COLLECTION', '0') != '0',
                   liveAIResearch=os.getenv('JUJU_LIVE_AI_RESEARCH', '0') != '0',
                   stagingOddsPilot=os.getenv('JUJU_STAGING_ODDS_PILOT', '0') == '1')
    store.save('scheduler-receipt', 'worker', receipt, now)
    return receipt


def _paid_activity(db, since):
    # PostgreSQL is required for this check. Cast timestamps rather than
    # comparing text: legacy import may contain offsets or differing precision.
    with db.connect() as conn:
        odds, ai, usage, odds_pending, ai_pending = conn.execute("""
            SELECT
              (SELECT count(*) FROM provider_claims WHERE at::timestamptz >= %s),
              (SELECT count(*) FROM ai_research_claims WHERE claimed_at::timestamptz >= %s),
              (SELECT count(*) FROM usage WHERE credits > 0 AND at::timestamptz >= %s),
              (SELECT count(*) FROM provider_claims WHERE state='pending'),
              (SELECT count(*) FROM ai_research_claims WHERE state='pending')
        """, (since, since, since)).fetchone()
    return {'oddsClaimsSince': odds, 'aiClaimsSince': ai, 'positiveUsageRowsSince': usage,
            'pendingOddsClaims': odds_pending, 'pendingAIClaims': ai_pending}


def _recurring_cycles(db, expected, since, now, odds_pilot=False):
    """Two consecutive successful same-revision cycles, separated by real cadence.

    A single successful manual execution (even with the right environment)
    does not prove the continuously running worker has restarted its loop.
    """
    recent = db.recent('scheduler-receipt', 'worker', limit=2)
    if len(recent) != 2:
        return False
    newer, older = recent
    intervals = []
    times = []
    executions = []
    for item in (older, newer):
        row = item.get('data') or {}
        started = timestamp(row.get('startedAt'))
        finished = timestamp(row.get('finishedAt'))
        ingested = timestamp(item.get('ingestedAt'))
        interval = row.get('intervalHintSeconds')
        execution = row.get('executionMode', 'continuous')
        budget = row.get('budget') or {}
        if not (started and finished and ingested and since <= started <= finished <= ingested <= now
                and recurring_interval(interval) and row.get('releaseSha') == expected
                and execution in ('continuous', 'cron') and (execution != 'cron' or interval >= 300)
                and row.get('mode') == ('live' if odds_pilot else 'saved_replay') and row.get('status') == 'ok'
                and row.get('validationStatus') == 'ok' and row.get('liveCollection') is odds_pilot
                and row.get('liveAIResearch') is False):
            return False
        if odds_pilot and not (row.get('stagingOddsPilot') is True and execution == 'cron'
                and interval == PILOT_CADENCE
                and type(budget.get('dailyLimit')) is int and 0 < budget['dailyLimit'] <= PILOT_DAILY_MAX
                and type(budget.get('monthlyLimit')) is int and 0 < budget['monthlyLimit'] <= PILOT_MONTHLY_MAX):
            return False
        intervals.append(interval)
        executions.append(execution)
        times.append((started, finished))
    if intervals[0] != intervals[1] or executions[0] != executions[1] or times[1][0] < times[0][1]:
        return False
    if executions[0] == 'cron':
        gap = (times[1][0] - times[0][0]).total_seconds()
        return intervals[0] - 60 <= gap <= intervals[0] * 1.5
    gap = (times[1][0] - times[0][1]).total_seconds()
    return intervals[0] - 5 <= gap <= intervals[0] * 3


def verify_staging_release(db, expected, since, now, *, odds_pilot=False):
    """Call inside a read-only repeatable-read scope from the deployed web service.

    This proves two consecutive matching saved worker receipts in this database, not
    the number of deployed worker replicas or external provider invoice totals.
    """
    if not valid_revision(expected) or not since or since >= now:
        raise ValueError('Expected full commit SHA and past timezone-aware rollout cutoff.')
    if validate_environment() != 'web' or db.backend != 'postgres' or not (
            db.private_schema or '').startswith('juju_staging_'):
        raise ValueError('Run from the deployed standalone staging web service.')
    db.check_ready()
    receipt = (db.latest('scheduler-receipt', 'worker') or {}).get('data') or {}
    worker = worker_health(db, now)
    started = timestamp(receipt.get('startedAt'))
    finished = timestamp(receipt.get('finishedAt'))
    activity = _paid_activity(db, since)
    checks = {
        'privateSchemaReady': True,
        'webRevisionMatches': release_revision() == expected,
        'workerRevisionMatches': receipt.get('releaseSha') == expected,
        'workerHealthy': worker['healthy'],
        'workerRecurringAfterRollout': _recurring_cycles(db, expected, since, now, odds_pilot),
        'workerCompletedAfterRollout': bool(started and finished and since <= started <= finished <= now),
        'workerValidationPassed': receipt.get('validationStatus') == 'ok',
    }
    if odds_pilot:
        checks.update(workerOddsOnly=receipt.get('stagingOddsPilot') is True and receipt.get('liveCollection') is True
                      and receipt.get('liveAIResearch') is False and receipt.get('mode') == 'live',
                      noNewAIClaims=activity['aiClaimsSince'] == 0,
                      noPendingOddsClaims=activity['pendingOddsClaims'] == 0)
    else:
        checks.update(workerSavedReplay=receipt.get('mode') == 'saved_replay' and receipt.get('status') == 'ok',
                      workerPaidFlagsDisabled=receipt.get('liveCollection') is False and receipt.get('liveAIResearch') is False,
                      noNewPaidClaimsOrUsage=not any(activity[k] for k in ('oddsClaimsSince', 'aiClaimsSince', 'positiveUsageRowsSince')),
                      noPendingClaims=activity['pendingOddsClaims'] == activity['pendingAIClaims'] == 0)
    return {'passed': all(checks.values()), 'checks': checks, 'worker': worker,
            'paidActivity': activity, 'rolloutSince': since.isoformat(), 'oddsPilot': odds_pilot,
            'limitations': ['worker replica count requires host verification',
                            'paid activity is based on Juju ledgers, not provider invoices',
                            'login, browser latency and managed backup require separate verification']}
