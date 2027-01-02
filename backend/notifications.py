"""Bounded notification selection from saved worker alerts; no new channels."""
from datetime import timedelta
from hashlib import sha256
import json

from .providers import timestamp

PROVIDER = 'agent-notification-attempt'
COOLDOWN = timedelta(hours=1)
MATERIAL = {'line_move', 'injury_flip', 'thesis_flip'}


def claim_batch(db, alerts, now):
    """Record attempt before transport to prevent alert storms on ambiguous I/O.

    The shared worker lock serializes claims. Scheduled checks without a
    material change remain visible in the feed, not in outbound notifications.
    """
    selected = []
    for alert in alerts:
        kind = alert.get('kind')
        trigger = alert.get('trigger')
        if trigger in {'scheduled_recheck', 'next_check_window'} and not alert.get('flipped'):
            continue
        fields = [kind, alert.get('league'), alert.get('eventId'), alert.get('detail')]
        incident = alert.get('incidentId') if kind == 'odds_quota_mismatch' else None
        if incident:
            fields += [incident]
        if kind in MATERIAL and alert.get('eventId'):
            fields += [alert.get('generatedAt'), trigger]
        key = sha256(json.dumps(fields, separators=(',', ':')).encode()).hexdigest()
        previous = db.latest(PROVIDER, key)
        observed = timestamp((previous or {}).get('ingestedAt'))
        # Game-specific changes are one attempt each; operational messages
        # can recur only after the cooldown. Ambiguous failures aren't retried immediately.
        if observed and (incident or kind in MATERIAL and alert.get('eventId') or now - observed < COOLDOWN):
            continue
        db.save(PROVIDER, key, {'status': 'attempted', 'kind': kind, 'league': alert.get('league'),
                                'eventId': alert.get('eventId')}, now)
        selected.append(alert)
    return selected
