"""Reviewed hoopR season exports for future private basketball forecasts only.

The archives share ESPN event IDs with the rolling scoreboards. They are a
fallback distribution channel, never independent corroboration or a grade.
"""
from collections import Counter
from datetime import timedelta
from hashlib import sha256
from io import BytesIO

from .providers import ProviderError, timestamp
from .schedule_feed import ET, normalize

# Reviewed 2026-27 schedules. Verify bytes before passing anything to Arrow.
PREVIOUS = {
    'nba': ('nba', 46, '94333b52dcce82f4938146738e5c3c6fc24a8c38',
            '24bb89462148a4679d5463deba4a4969a110908904d158b9051346a6fd7420ef'),
    'ncaab': ('mbb', 41, '2ac8b2ccf0a883b2d5e774c1813572030799cacb',
              'e3ae0e72cf64891ee28ba3de11b4c26539fe797db0a8e2017dda860b036f4ad5'),
}
FILES = {
    'nba': ('nba', 46, '03bea1caba96488c8b41ee5e2d2b154371152da1',
            'bcbac7d6f7cafd8253882c232b1db9f262558de31d3452ebab104901fff8d93f'),
    'ncaab': ('mbb', 41, 'b16693900d53bedf8dcc7dfea2ff131a0d3d8051',
              '1ddd8e00edfa8d8e64fffb246d2c98d74d0d93fbf1d9c6458e218448c535bae0'),
}
COLUMNS = ('id uid game_id season season_type date start_date neutral_site status_type_name '
           'status_type_state status_type_completed home_id away_id home_display_name '
           'away_display_name home_score away_score').split()
SOURCE = 'hoopr-training-2027'


def url(league, revision=None):
    code, _, pinned, _ = FILES[league]
    revision = revision or pinned
    return (f'https://raw.githubusercontent.com/sportsdataverse/hoopR-{code}-data/'
            f'{revision}/{code}/schedules/parquet/{code}_schedule_2027.parquet')


def _fixtures(rows, league, observed, *, upcoming):
    league_id = FILES[league][1]
    ids = Counter(r['game_id'] for r in rows)
    candidates = []
    for r in rows:
        event = r['game_id']
        tip = timestamp(r['date'])
        h, a = r['home_display_name'], r['away_display_name']
        hs, aws = r['home_score'], r['away_score']
        if (type(event) is not int or event <= 0 or ids[event] != 1 or r['id'] != event
                or r['uid'] != f's:40~l:{league_id}~e:{event}~c:{event}'
                or r['season'] != 2027 or r['season_type'] != 2
                or not tip or tip != timestamp(r['start_date']) or type(r['neutral_site']) is not bool
                or any(type(x) is not int or x <= 0 for x in (r['home_id'], r['away_id']))
                or r['home_id'] == r['away_id']
                or not all(isinstance(x,str) and 0 < len(x) <= 120 and normalize(x) for x in (h,a))
                or normalize(h) == normalize(a)):
            continue
        game = dict(eventId=f'espn:{league}:{event}', home=h, away=a, kickoff=tip.isoformat(),
                    sourceDay=tip.astimezone(ET).date().isoformat())
        if upcoming:
            if (not observed < tip <= observed + timedelta(days=2)
                    or r['status_type_completed'] is not False or r['status_type_state'] != 'pre'
                    or r['status_type_name'] != 'STATUS_SCHEDULED'):
                continue
            game.update(neutralSite=r['neutral_site'], sourceEventId=str(event))
        else:
            if (tip >= observed or r['status_type_completed'] is not True or r['status_type_state'] != 'post'
                    or r['status_type_name'] != 'STATUS_FINAL'
                    or any(type(x) is not int or not 0 < x <= 250 for x in (hs,aws)) or hs == aws):
                continue
            game.update(homeScore=hs, awayScore=aws, neutral=r['neutral_site'])
        candidates.append(game)
    appearances = Counter((g['sourceDay'],normalize(g[k])) for g in candidates for k in ('home','away'))
    return [g for g in candidates if all(appearances[g['sourceDay'],normalize(g[k])] == 1
                                        for k in ('home','away'))]


def completed(rows, league, observed):
    return _fixtures(rows, league, observed, upcoming=False)


def scheduled(rows, league, observed):
    return _fixtures(rows, league, observed, upcoming=True)


def collect(client, league):
    now = client.clock()
    digest = FILES[league][3]
    prior = client.store.latest(SOURCE, league)
    if prior and prior['data'].get('digest') == digest:
        return {'status':'saved', 'games':len(prior['data']['games'])}
    failed = client.store.latest(SOURCE+'-attempt', league)
    if failed and now - timestamp(failed['ingestedAt']) < timedelta(hours=12):
        return {'status':'cooldown'}
    try:
        body, _ = client.transport(url(league))
        if sha256(body).hexdigest() != digest:
            raise ValueError('unreviewed export')
        import pyarrow.parquet as pq
        table = pq.ParquetFile(BytesIO(body)).read(columns=COLUMNS, use_threads=False)
        games = completed(table.to_pylist(), league, client.clock())
        if not games:
            raise ValueError('empty export')
    except (ProviderError, OSError, ValueError, KeyError, ImportError, TypeError) as exc:
        result = {'status':'unavailable', 'category':type(exc).__name__}
        client.store.save(SOURCE+'-attempt', league, result, client.clock())
        return result
    client.store.save(SOURCE, league, dict(league=league,digest=digest,sourceUrl=url(league),
                                         games=games), client.clock())
    return {'status':'imported', 'games':len(games)}


def supplement(db, league, cutoff, days, games):
    if league not in FILES:
        return 0
    snap = db.latest(SOURCE, league)
    if snap and timestamp(snap['ingestedAt']) and timestamp(snap['ingestedAt']) >= cutoff:
        # A refresh must not erase the archive available at the quote cutoff.
        snap = next((s for s in db.recent(SOURCE, league, 2)
                     if timestamp(s['ingestedAt']) and timestamp(s['ingestedAt']) < cutoff), None)
    if not snap:
        return 0
    data, at = snap['data'], timestamp(snap['ingestedAt'])
    if (not at or at >= cutoff or data.get('league') != league or data.get('sample')
            or not any(data.get('digest') == pins[league][3] and data.get('sourceUrl') == url(league, pins[league][2])
                       for pins in (FILES, PREVIOUS))):
        return 0
    covered = {timestamp(g['kickoff']).astimezone(ET).date().isoformat() for g in games}
    existing = {g['eventId'] for g in games}
    before = len(games)
    for g in data['games']:
        tip = timestamp(g['kickoff'])
        if (tip and cutoff - timedelta(days=days) <= tip < at
                and tip.astimezone(ET).date().isoformat() == g['sourceDay']
                and g['sourceDay'] not in covered and g['eventId'] not in existing):
            games.append(dict(g, league=league, resultSnapshotId=snap['snapshotId'],
                              resultObservedAt=at.isoformat(), sourceUrl=data['sourceUrl']))
            existing.add(g['eventId'])
    return len(games) - before
