"""Private paired team boxes and schedule context, separate from model inputs."""
from collections import defaultdict
from datetime import timedelta
import json
import re
from hashlib import sha256, sha1
from io import BytesIO

from .providers import timestamp
from .matchup_signals import EXTRA, components, rates
from .schedule_feed import normalize
from .season_archive import completed, scheduled, COLUMNS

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
    opponents = defaultdict(list)
    histories = defaultdict(list)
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
        if all(all(type(r.get(k)) is int for k in EXTRA) for r in rows):
            left, right = rows
            offense = components(left, right)
            defense = components(right, left)
            if offense and defense:
                histories[left['team_display_name']].append((offense, defense))
                histories[right['team_display_name']].append((defense, offense))
        pace = sum(map(possession,rows))/2
        for side, other in [('home','away'),('away','home')]:
            names[normalize(g[side])].add(event[side+'_id'])
            stats[g[side]].append((pace,g[side+'Score']-g[other+'Score'],timestamp(g['kickoff'])))
            opponents[g[side]].append((g[other],100*(g[side+'Score']-g[other+'Score'])/pace))
    # Shrink small samples toward zero. This uses the season schedule alone.
    adjusted = dict.fromkeys(opponents,0.)
    prior = 8 if league=='nba' else 12
    for _ in range(30):
        adjusted = {team:sum(diff+adjusted[other] for other,diff in games)/(len(games)+prior)
                    for team,games in opponents.items()}
    teams = {}
    for name, rows in stats.items():
        if len(names[normalize(name)])!=1 or len(rows)<3:
            continue
        total = sum(r[0] for r in rows)
        teams[name] = dict(opponentAdjustedNet=adjusted[name],netRating=100*sum(r[1] for r in rows)/total,pace=total/len(rows),
                           games=len(rows),lastStart=max(r[2] for r in rows).isoformat())
        if len(histories[name]) == len(rows):
            teams[name]['fourFactors'] = rates(histories[name])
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
                               homeSchool=r.get('home_location'),awaySchool=r.get('away_location'),
                               kickoff=tip.isoformat(),venue=r['venue_id'],id=r['game_id']))
    return dict(teams=teams,through=through.isoformat(),venues=venues,
                method='season_raw_per_100_estimated_possessions_including_ot')


def discover(client,code,*,players=None):
    """Resolve the public branch once, then use immutable URLs for both files."""
    api = f'https://api.github.com/repos/sportsdataverse/hoopR-{code}-data'
    commits = json.loads(client.transport(api+'/commits?per_page=1')[0])
    revision = commits[0]['sha']
    if not re.fullmatch('[0-9a-f]{40}',revision):
        raise ValueError('invalid revision')
    tree = json.loads(client.transport(api+f'/git/trees/{revision}?recursive=1')[0])
    if tree['sha']!=revision or tree['truncated'] is not False:
        raise ValueError('incomplete metadata')
    def blob(path):
        entry, = [e for e in tree['tree'] if e['path']==code+'/'+path]
        if (entry['type']!='blob' or entry['mode']!='100644' or not 0<entry['size']<=5_000_000
                or not re.fullmatch('[0-9a-f]{40}',entry['sha'])):
            raise ValueError('invalid export')
        return entry['sha'],entry['size']
    if players is not None:
        try:
            players.append(blob('player_box/parquet/player_box_2027.parquet'))
        except (ValueError,KeyError,TypeError):
            pass
    return revision,blob(f'schedules/parquet/{code}_schedule_2027.parquet'),blob('team_box/parquet/team_box_2027.parquet')


def verified_table(body, expected, columns, *, max_rows=40000, optional=()):
    # Git blob identity checks transport consistency, not publisher trust.
    if isinstance(expected,tuple):
        oid,size = expected
        if len(body)!=size or sha1(f'blob {size}\0'.encode()+body,usedforsecurity=False).hexdigest()!=oid:
            raise ValueError('export mismatch')
    elif sha256(body).hexdigest()!=expected:
        raise ValueError('seed mismatch')
    import pyarrow.parquet as pq
    table = pq.ParquetFile(BytesIO(body),thrift_string_size_limit=2_000_000,thrift_container_size_limit=100_000)
    meta = table.metadata
    if (not 0<meta.num_rows<=max_rows or meta.num_columns>200 or meta.num_row_groups>100
            or sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups))>150_000_000
            or not set(columns)<=set(table.schema.names)):
        raise ValueError('unexpected season file')
    selected = list(columns) + [k for k in optional if k in table.schema.names]
    return table.read(columns=selected,use_threads=False).to_pylist()


def collect(client, league):
    code, revision, sched_sha, box_sha = PINS[league]
    provider = league+'-ratings'
    prior = client.store.latest(provider,league)
    old = prior['data'] if prior else {}
    now = client.clock()
    last = client.store.latest(provider+'-attempt',league)
    def retained(status):
        if not prior:
            return dict(status=status)
        stale = now-timestamp(old['through'])>timedelta(days=7)
        return dict(status='stale' if stale else 'saved',teams=len(old['teams']),through=old['through'],refresh=status)
    if last and now-timestamp(last['ingestedAt'])<timedelta(hours=12):
        return retained('cooldown')
    if prior and old.get('contextVersion')==4 and now-timestamp(prior['ingestedAt'])<timedelta(days=1):
        return retained('current')
    try:
        from . import rotation_signals
        player_files = []
        if prior or now-timestamp('2026-12-30T03:00:00Z')>timedelta(days=7):
            revision,sched_sha,box_sha = discover(client,code,players=player_files)
            if revision==old.get('revision') and old.get('contextVersion')==4 and old.get('rotationTeams'):
                client.store.save(provider+'-attempt',league,{'status':'unchanged'},client.clock())
                return retained('unchanged')
        base = f'https://raw.githubusercontent.com/sportsdataverse/hoopR-{code}-data/{revision}/{code}/'
        source = base+'team_box/parquet/team_box_2027.parquet'
        schedule = base+f'schedules/parquet/{code}_schedule_2027.parquet'
        a,b = client.transport(schedule)[0],client.transport(source)[0]
        fixtures = verified_table(a,sched_sha,COLUMNS+['venue_id','home_location','away_location'])
        boxes = verified_table(b,box_sha,BOX,optional=EXTRA)
        data = summarize(league,fixtures,boxes,client.clock())
        if prior and (timestamp(data['through'])<timestamp(old['through'])
                      or len(data['teams'])<.95*len(old['teams'])
                      or sum(t['games'] for t in data['teams'].values())<.98*sum(t['games'] for t in old['teams'].values())):
            raise ValueError('regressive update')
        if revision==PINS[league][1] and not player_files:
            player_files.append(rotation_signals.SEEDS[league])
        data.update(contextVersion=4,rotationTeams=0,scheduledSites=scheduled(fixtures,league,now))
        if player_files:
            try:
                url = base+'player_box/parquet/player_box_2027.parquet'
                raw = client.transport(url)[0]
                table = verified_table(raw,player_files[0],rotation_signals.COLUMNS,max_rows=300000)
                rotations = rotation_signals.summarize(league,fixtures,table,client.clock())
                for team,stats in data['teams'].items():
                    if team in rotations and rotations[team]['lastStart']==stats['lastStart']:
                        stats.update(rotations[team])
                        data['rotationTeams']+=1
                data.update(rotationUrl=url,rotationDigest=sha256(raw).hexdigest())
            except Exception as exc:
                data['rotationError'] = type(exc).__name__
        data.update(rolling=True,boxDigest=sha256(b).hexdigest(),scheduleDigest=sha256(a).hexdigest())
    except Exception as exc:
        result = dict(status='unavailable',category=type(exc).__name__)
        client.store.save(provider+'-attempt',league,result,client.clock())
        return dict(retained('unavailable'),category=result['category'])
    at = client.clock()
    data.update(sourceUrl=source,scheduleUrl=schedule,revision=revision,observedAt=at.isoformat())
    client.store.save(provider,league,data,at)
    return dict(status='imported',teams=len(data['teams']),through=data['through'],rotationTeams=data['rotationTeams'])


def venue_change(data, row, team, previous):
    from .schedule_feed import same_fixture
    venues = data.get('venues',[])
    current = [v for v in venues if same_fixture(row,v)]
    prior = [v for v in venues if abs(timestamp(v['kickoff'])-previous)<=timedelta(minutes=15)
             and normalize(team) in (normalize(v['home']),normalize(v['away']))]
    if len(current)==len(prior)==1 and current[0]['id']!=prior[0]['id']:
        return current[0]['venue']!=prior[0]['venue']


def schedule_context(db,row,now):
    """Descriptive facts only for an unpriced, unchanged public fixture."""
    from .pregame_features import Reader,numeric
    from .schedule_feed import same_fixture
    league = row.get('league')
    tip = timestamp(row.get('kickoff'))
    if (league not in PINS or not row.get('scheduleOnly') or row.get('sample') or row.get('scheduleChanged')
            or not tip or tip<=now or not row.get('eventId','').startswith('espn:'+league+':')):
        return None
    item = Reader(db,league)._ratings(row,now)
    if not item:
        return None
    data = item['data']
    venues = [v for v in data.get('venues',[]) if same_fixture(v,row)]
    if (len(venues)!=1 or row['eventId']!=f"espn:{league}:{venues[0]['id']}"
            or timestamp(venues[0]['kickoff'])<=now or not data.get('rolling')):
        return None
    stats = []
    for side in ('away','home'):
        matches = [v for k,v in data['teams'].items() if normalize(row[side])==normalize(k)]
        if len(matches)!=1:
            continue
        team = matches[0]
        last = timestamp(team.get('lastStart'))
        if (last and now-last<=timedelta(days=21 if league=='ncaab' else 7) and last<=timestamp(data['through'])
                and numeric(team.get('pace'),30,150) and numeric(team.get('netRating'),-100,100)
                and type(team.get('games')) is int and team['games']>=3):
            stats.append(dict(team=row[side],games=team['games'],lastStart=team['lastStart'],
                              netRating=round(team['netRating'],1),pace=round(team['pace'],1)))
    if stats:
        return dict(teams=stats,sourceUrl=data['sourceUrl'])
