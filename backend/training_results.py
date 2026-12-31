"""Completed basketball scoreboards for future private forecasts only."""
import json
from collections import Counter
from datetime import timedelta

from .basketball_shadow_margin import CONFIG
from .providers import ProviderError, timestamp
from .schedule_feed import ET, failure_reason, normalize, parse, source_url, scoreboard_request, scoreboard_hold


def _archive_days(db, league, now):
    # Only a reviewed regular-season import may narrow the backfill queue.
    # This does not alter the model lookback or claim full scoreboard coverage.
    from .season_archive import FILES, SOURCE, url
    snapshot = db.latest(SOURCE, league)
    if not snapshot:
        return set()
    data = snapshot['data']
    at = timestamp(snapshot.get('ingestedAt'))
    if (not at or at > now or data.get('sample') or data.get('league') != league
            or data.get('digest') != FILES[league][3] or data.get('sourceUrl') != url(league)):
        return set()
    return {game['sourceDay'] for game in data.get('games', [])
            if (tip := timestamp(game.get('kickoff'))) and tip < at
            and tip.astimezone(ET).date().isoformat() == game.get('sourceDay')}


def _dates(db, league, now):
    """Read retry metadata without loading an entire season into the worker."""
    local = now.astimezone(ET)
    days = [(local.date() - timedelta(days=n)).isoformat()
            for n in range(1 if local.hour >= 5 else 2, CONFIG[league][0] + 1)]
    success = "body::jsonb->>'ok' = 'true'" if db.backend == 'postgres' else "json_extract(body, '$.ok') = 1"
    with db.connect() as conn:
        rows = conn.execute(db._sql(f"""
            SELECT target, MAX(at), COUNT(*), MAX(CASE WHEN {success} THEN 1 ELSE 0 END)
            FROM snapshots WHERE provider=? AND target BETWEEN ? AND ? GROUP BY target
        """), ('training-finals-' + league, days[-1], days[0])).fetchall()
    attempted = {day for day, *_ in rows}
    unseen = [day for day in days if day not in attempted]
    # Oldest attempt first. If a batch shares a timestamp, use the more recent game day.
    retry = [(at, day) for day, at, tries, ok in rows if not ok
             and now - timestamp(at) >= timedelta(hours=6 if tries == 1 else 24)]
    retry.sort(key=lambda item: (item[0], -int(item[1].replace('-', ''))))
    return unseen, [day for _, day in retry], len(attempted), sum(row[3] for row in rows)


def collect(client, league, *, limit=2):
    """Prioritize recent dates and prevent empty or broken dates starving older ones."""
    now = client.clock()
    provider = 'training-finals-' + league
    unseen, retry, attempted, successful = _dates(client.store, league, now)
    limit = min(4, max(1, limit))
    # Freshly completed dates take precedence over retries of older archives.
    newest = (now.astimezone(ET).date() - timedelta(days=1)).isoformat()
    fresh = [newest] if newest in unseen else []
    archived = _archive_days(client.store, league, now)
    first = min(archived, default=None)
    # Don't keep probing offseason dates or retry failed dates already
    # represented in the archive. Still try each in-season date once.
    pending = [day for day in unseen if day != newest and (not first or day >= first)]
    retries = [day for day in retry if day not in archived and (not first or day >= first)]
    queue = fresh + retries[:1] + pending + retries[1:]
    summary = {'dates': 0, 'games': 0, 'failed': 0, 'windowDays': CONFIG[league][0],
               'archiveFirstDay': first, 'deferredDates': len(unseen) + len(retry) - len(queue)}
    denied = {'http_401','http_403','http_429'}
    for item in client.store.recent(provider, limit=32):
        at = timestamp(item['ingestedAt'])
        if at and now - at >= timedelta(hours=6):
            break
        if at and item['data'].get('reason') in denied:
            summary['backfillHeldUntil'] = (at + timedelta(hours=6)).isoformat()
            summary['holdReason'] = item['data']['reason']
            queue = []
            break
    until = scoreboard_hold(client)
    if until and not summary.get('backfillHeldUntil'):
        summary.update(backfillHeldUntil=until,holdReason='access_cooldown')
        queue = []
    newly_attempted = 0
    for day in queue[:limit]:
        url = source_url(league, day)
        try:
            body, _ = scoreboard_request(client, url)
            rows = parse(body, league, day, finals=True)
            data = dict(day=day, sourceUrl=url, games=rows, ok=True)
            summary['games'] += len(rows)
        except (ProviderError, ValueError, OSError) as exc:
            summary['failed'] += 1
            reason = failure_reason(exc)
            summary.setdefault('failures', {})[day] = reason
            data = dict(day=day, sourceUrl=url, games=[], ok=False, reason=reason)
        stored = client.clock()
        client.store.save(provider, day, data, stored)
        summary['dates'] += 1
        if day in unseen:
            attempted += 1
            newly_attempted += 1
        if data.get('reason') in denied:
            summary['backfillHeldUntil'] = (stored + timedelta(hours=6)).isoformat()
            summary['holdReason'] = data['reason']
            break
    summary['successfulDates'] = successful + summary['dates'] - summary['failed']
    summary['pendingRetry'] = attempted - summary['successfulDates']
    summary['unseenDates'] = len(unseen) - newly_attempted
    return summary


def supplement(db, league, cutoff, days, games, excluded):
    """Never combine two sources for a league date or transplant a grade."""
    covered = {timestamp(g['kickoff']).astimezone(ET).date().isoformat() for g in games}
    seen, rows = set(), []
    # Limit by date, not raw receipt count. Repeated errors must not evict
    # older successes. Only worker timestamps (UTC) precede the forecast.
    earliest = (cutoff - timedelta(days=days)).astimezone(ET).date().isoformat()
    latest = cutoff.astimezone(ET).date().isoformat()
    with db.connect() as conn:
        saved = conn.execute(db._sql('''
            SELECT id,at,body,target FROM snapshots
            WHERE provider=? AND target BETWEEN ? AND ? ORDER BY id DESC
        '''), ('training-finals-' + league, earliest, latest)).fetchall()
    for sid, stored, body, target in saved:
        data, at = json.loads(body), timestamp(stored)
        day = data.get('day')
        if (not at or at >= cutoff or not data.get('ok') or not day or day != target or day in seen or day in covered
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
            rows.append(dict(g, league=league, neutral=g['neutralSite'], resultSnapshotId=sid,
                             resultObservedAt=at.isoformat(), sourceUrl=data['sourceUrl'], sourceDay=day))
    ids = Counter(g['eventId'] for g in rows)
    appearances = Counter((g['sourceDay'], normalize(g[k])) for g in rows for k in ('home','away'))
    for g in rows:
        if ids[g['eventId']] != 1 or any(appearances[g['sourceDay'], normalize(g[k])] != 1 for k in ('home','away')):
            excluded['ambiguous_scoreboard'] += 1
        else:
            games.append(g)
