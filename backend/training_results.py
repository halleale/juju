"""Completed basketball scoreboards for future private forecasts only."""
from collections import Counter
from datetime import timedelta

from .providers import ProviderError, timestamp
from .schedule_feed import ET, failure_reason, normalize, parse, source_url


def collect(client, league):
    """Walk back two dates per cycle. Keep past-day failures off the hot path."""
    now = client.clock()
    local = now.astimezone(ET)
    provider = 'training-finals-' + league
    previous = client.store.recent(provider, limit=100)
    seen = {s['data']['day'] for s in previous if s['data'].get('ok')
            or now - timestamp(s['ingestedAt']) < timedelta(hours=6)}
    summary = {'dates': 0, 'games': 0, 'failed': 0}
    # Allow late games to finish before the first observation.
    for offset in range(1 if local.hour >= 5 else 2, 31):
        day = (local.date() - timedelta(days=offset)).isoformat()
        if day in seen:
            continue
        url = source_url(league, day)
        try:
            body, _ = client.transport(url)
            rows = parse(body, league, day, finals=True)
            data = dict(day=day, sourceUrl=url, games=rows, ok=True)
            summary['games'] += len(rows)
        except (ProviderError, ValueError, OSError) as exc:
            summary['failed'] += 1
            reason = failure_reason(exc)
            summary.setdefault('failures', {})[day] = reason
            data = dict(day=day, sourceUrl=url, games=[], ok=False, reason=reason)
        client.store.save(provider, day, data, client.clock())
        summary['dates'] += 1
        if summary['dates'] == 2:
            break
    return summary


def supplement(db, league, cutoff, days, games, excluded):
    """Never combine two sources for a league date or transplant a grade."""
    covered = {timestamp(g['kickoff']).astimezone(ET).date().isoformat() for g in games}
    seen, rows = set(), []
    for snap in db.recent('training-finals-' + league, limit=240):
        data, at = snap['data'], timestamp(snap['ingestedAt'])
        day = data.get('day')
        if (not at or at >= cutoff or not data.get('ok') or not day or day in seen or day in covered
                or data.get('sourceUrl') != source_url(league, day)):
            continue
        seen.add(day)
        for g in data['games']:
            tip = timestamp(g['kickoff'])
            if (not tip or not cutoff - timedelta(days=days) <= tip < at
                    or tip.astimezone(ET).date().isoformat() != day
                    or g['eventId'] != f"espn:{league}:{g['sourceEventId']}"
                    or type(g.get('neutralSite')) is not bool):
                continue
            rows.append(dict(g, league=league, neutral=g['neutralSite'], resultSnapshotId=snap['snapshotId'],
                             resultObservedAt=at.isoformat(), sourceUrl=data['sourceUrl'], sourceDay=day))
    ids = Counter(g['eventId'] for g in rows)
    appearances = Counter((g['sourceDay'], normalize(g[k])) for g in rows for k in ('home','away'))
    for g in rows:
        if ids[g['eventId']] != 1 or any(appearances[g['sourceDay'], normalize(g[k])] != 1 for k in ('home','away')):
            excluded['ambiguous_scoreboard'] += 1
        else:
            games.append(g)
