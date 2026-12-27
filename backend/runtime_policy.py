"""Explicit acquisition policy shared by startup, storage, and the worker.

The default private staging deployment is held. A deliberately configured
existing odds-only pilot may keep its bounded, externally scheduled cadence;
it never enables paid AI or increases the pilot's configured credit ceiling.
"""
import os

PILOT_DAILY_MAX = 240
PILOT_MONTHLY_MAX = 19000
PILOT_CADENCE = 1800


def worker_execution():
    return os.getenv('JUJU_WORKER_EXECUTION', 'continuous')


def validate_acquisition_policy(role, schema):
    live = os.getenv('JUJU_LIVE_COLLECTION', '0')
    ai = os.getenv('JUJU_LIVE_AI_RESEARCH', '0')
    pilot = os.getenv('JUJU_STAGING_ODDS_PILOT', '0')
    if any(value not in ('0', '1') for value in (live, ai, pilot)):
        raise ValueError('Acquisition flags must be exactly 0 or 1.')
    if role == 'web' and (live != '0' or ai != '0' or pilot != '0'):
        raise ValueError('Web cannot enable paid acquisition.')
    if pilot == '1':
        if role != 'worker' or not schema.startswith('juju_staging_') or live != '1' or ai != '0':
            raise ValueError('The staging pilot is odds-only, worker-only and staging-only.')
        try:
            daily = int(os.environ['ODDS_DAILY_CREDIT_LIMIT'])
            monthly = int(os.environ['ODDS_MONTHLY_CREDIT_LIMIT'])
            interval = int(os.environ['JUJU_WORKER_INTERVAL'])
        except (ValueError, KeyError):
            raise ValueError('Explicit pilot cadence and credit limits are required.') from None
        if not (worker_execution() == 'cron' and interval == PILOT_CADENCE
                and 0 < daily <= PILOT_DAILY_MAX and 0 < monthly <= PILOT_MONTHLY_MAX):
            raise ValueError('Staging odds pilot must retain its 30-minute schedule and bounded limits.')
    elif schema.startswith('juju_staging_') and (live != '0' or ai != '0'):
        raise ValueError('Staging must remain in saved-data mode unless the bounded odds-only pilot is explicitly configured.')
    return pilot == '1'
