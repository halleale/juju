"""Private paired team boxes and schedule context, separate from model inputs."""
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
from io import BytesIO

from .providers import timestamp
from .schedule_feed import normalize
from .season_archive import completed, COLUMNS

# Reviewed schedule and box bytes from the same immutable season revision.
PINS = {
    'nba': ('nba','9422c159355bf29c941fbb36ab8b7dc1648795fd',
            '5ac89be627d42c70d550f1aaa4ed7b40d8372e37cc907e945818807f9560d906',
            'd82d400ccca9736ec0fbcdf384bc0e4a6b64861f2b9967f5e70b622230fd38ea'),
    'ncaab': ('mbb','3dfa5d3f41a4536e9c0071c6c9662ba98b18ed59',
              'dde36e29f701a08597df37b32093f41d7abe3864f12c82f89e8f30c7def996f9',
              '192d35b43648188f96603cf5ca2de160a1e5da282af097fe8142ee44a00ad785'),
}
STATS = ['field_goals_attempted','free_throws_attempted','offensive_rebounds','total_turnovers']
BOX = ['game_id','season','season_type','game_date_time','team_home_away','team_display_name',
       'team_score','opponent_team_score','team_id','opponent_team_id'] + STATS


def possession(row):
    if not all(type(row[k]) is int and 0 <= row[k] <= 180 for k in STATS):
        return None
    fg, ft, orb, turnovers = (row[k] for k in STATS)
    value = fg + .44*ft - orb + turnovers
    return value if 30 <= value <= 150 else None


def summarize(league, schedule, boxes, now):
    games = completed(schedule, league, now)
    by_id = {r['game_id']:r for r in schedule}
    pairs, stats, names = defaultdict(list), defaultdict(list), defaultdict(set)
    for r in boxes:
        pairs[r['game_id']].append(r)
    for g in games:
        key = int(g['eventId'].split(':')[-1])
        rows, event = pairs[key], by_id[key]
        if len(rows)!=2 or {r['team_home_away'] for r in rows}!={'home','away'}:
            continue
        if not all(r['season']==2027 and r['season_type']==2
                   and r['game_date_time']==timestamp(g['kickoff'])
                   and r['team_id']==event[side+'_id'] and r['opponent_team_id']==event[other+'_id']
                   and r['team_display_name']==g[side] and r['team_score']==g[side+'Score']
                   and r['opponent_team_score']==g[other+'Score'] and possession(r)
                   for r in rows for side in [r['team_home_away']]
                   for other in ['away' if side=='home' else 'home']):
            continue
        pace = sum(map(possession,rows))/2
        for side, other in [('home','away'),('away','home')]:
            names[normalize(g[side])].add(event[side+'_id'])
            stats[g[side]].append((pace,g[side+'Score']-g[other+'Score'],timestamp(g['kickoff'])))
    teams = {}
    for name, rows in stats.items():
        if len(names[normalize(name)])!=1 or len(rows)<3:
            continue
        total = sum(r[0] for r in rows)
        teams[name] = dict(netRating=100*sum(r[1] for r in rows)/total,pace=total/len(rows),
                           games=len(rows),lastStart=max(r[2] for r in rows).isoformat())
    if not teams:
        raise ValueError('no matched teams')
    through = max(timestamp(t['lastStart']) for t in teams.values())
    if now-through > timedelta(days=7):
        raise ValueError('stale boxes')
    # Only preserve venue identity for imminent fixtures. No future scores.
    venues = []
    for r in schedule:
        tip = timestamp(r['date'])
        if (r['season']==2027 and r['season_type']==2 and tip and abs(tip-now)<=timedelta(days=8)
                and type(r['venue_id']) is int and r['venue_id']>0):
            venues.append(dict(home=r['home_display_name'],away=r['away_display_name'],
                               kickoff=tip.isoformat(),venue=r['venue_id'],id=r['game_id']))
    return dict(teams=teams,through=through.isoformat(),venues=venues,
                method='season_raw_per_100_estimated_possessions_including_ot')


def collect(client, league):
    code, revision, sched_sha, box_sha = PINS[league]
    provider = league+'-ratings'
    prior = client.store.latest(provider,league)
    if prior and prior['data'].get('revision')==revision:
        data = prior['data']
        status = 'stale' if client.clock()-timestamp(data['through'])>timedelta(days=7) else 'saved'
        return dict(status=status,teams=len(data['teams']),through=data['through'])
    failed = client.store.latest(provider+'-attempt',league)
    if failed and client.clock()-timestamp(failed['ingestedAt'])<timedelta(hours=12):
        return dict(status='cooldown')
    base = f'https://raw.githubusercontent.com/sportsdataverse/hoopR-{code}-data/{revision}/{code}/'
    source = base+'team_box/parquet/team_box_2027.parquet'
    schedule = base+f'schedules/parquet/{code}_schedule_2027.parquet'

    def read(url, digest, columns):
        import pyarrow.parquet as pq
        body, _ = client.transport(url)
        if sha256(body).hexdigest()!=digest:
            raise ValueError('unreviewed export')
        return pq.ParquetFile(BytesIO(body)).read(columns=columns,use_threads=False).to_pylist()

    try:
        fixtures = read(schedule,sched_sha,COLUMNS+['venue_id'])
        boxes = read(source,box_sha,BOX)
        data = summarize(league,fixtures,boxes,client.clock())
    except Exception as exc:
        result = dict(status='unavailable',category=type(exc).__name__)
        client.store.save(provider+'-attempt',league,result,client.clock())
        return result
    at = client.clock()
    data.update(sourceUrl=source,scheduleUrl=schedule,revision=revision,observedAt=at.isoformat())
    client.store.save(provider,league,data,at)
    return dict(status='imported',teams=len(data['teams']),through=data['through'])


def venue_change(data, row, team, previous):
    from .schedule_feed import same_fixture
    venues = data.get('venues',[])
    current = [v for v in venues if same_fixture(row,v)]
    prior = [v for v in venues if abs(timestamp(v['kickoff'])-previous)<=timedelta(minutes=15)
             and normalize(team) in (normalize(v['home']),normalize(v['away']))]
    if len(current)==len(prior)==1 and current[0]['id']!=prior[0]['id']:
        return current[0]['venue']!=prior[0]['venue']
