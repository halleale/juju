"""Descriptive team score history. Separate from model, picks, and offer grading."""
import argparse
import csv
from datetime import timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re

from .nfl_matchup_stats import TEAMS, kickoff as nfl_kickoff
from .providers import timestamp
from .store import open_store, utcnow

PROVIDER = 'team-results-history'
LEAGUES = ('nfl', 'nba', 'ncaab')
MAX_ROWS = 10000
MAX_TEAM_ROWS = 120
SOURCES = {'nfl': 'nflverse', 'nba': 'BALLDONTLIE', 'ncaab': 'CollegeBasketballData'}
SOURCE_URLS = {'nba': 'https://docs.balldontlie.io/', 'ncaab': 'https://www.collegebasketballdata.com/'}
ODDS_SOURCE = 'https://the-odds-api.com/liveapi/guides/v4/#get-scores'


def season_for(league, kickoff):
    # Normalize to the season's starting year. NFL Jan/Feb games belong to prior season.
    if league == 'nfl':
        return kickoff.year - int(kickoff.month <= 2)
    return kickoff.year - int(kickoff.month < 7)


def valid_result(row, league, season, cutoff):
    if not isinstance(row, dict):
        return False
    tip = timestamp(row.get('kickoff'))
    names = [row.get(k) for k in ('home', 'away')]
    scores = [row.get(k) for k in ('homeScore', 'awayScore')]
    return bool(tip and tip < cutoff and season_for(league, tip) == season
        and isinstance(row.get('eventId'), str) and 0 < len(row['eventId']) <= 128
        and all(isinstance(n, str) and 0 < len(n) <= 120 and n == n.strip() for n in names)
        and names[0] != names[1]
        and all(type(v) is int and 0 <= v <= 250 for v in scores)
        and (league == 'nfl' or scores[0] != scores[1])
        and sum(scores) > 0)


def build_packet(rows, league, season, source_url, revision, now):
    if league not in LEAGUES or not isinstance(season, int) or not 1999 <= season <= now.year:
        raise ValueError('Unsupported league or season.')
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40,64}', revision):
        raise ValueError('Source revision must be a commit or file digest.')
    if league == 'nfl':
        if source_url != f'https://github.com/nflverse/nfldata/blob/{revision}/data/games.csv':
            raise ValueError('NFL source must be the pinned nflverse schedule.')
    elif source_url != SOURCE_URLS[league]:
        raise ValueError('Unsupported basketball source.')
    unique = {}
    for row in rows:
        if not valid_result(row, league, season, now):
            raise ValueError('Invalid historical result.')
        item = {k: row[k] for k in ('eventId','home','away','kickoff','homeScore','awayScore')}
        item['kickoff'] = timestamp(item['kickoff']).isoformat()
        prior = unique.get(item['eventId'])
        if prior and prior != item:
            raise ValueError('Conflicting result for source event.')
        unique[item['eventId']] = item
        if len(unique)>MAX_ROWS:
            raise ValueError('Historical packet exceeds row cap.')
    # Refuse ambiguous repeated team pair/day under multiple source IDs.
    games = sorted(unique.values(), key=lambda row:(row['kickoff'],row['eventId']))
    identities = {(timestamp(r['kickoff']).date(), *sorted((r['home'],r['away']))) for r in games}
    if len(identities) != len(games):
        raise ValueError('Ambiguous same-day matchup identifiers.')
    if not games:
        raise ValueError('No completed results for the requested season.')
    return {'schemaVersion':1,'league':league,'season':season,'source':SOURCES[league],
            'sourceUrl':source_url,'sourceRevision':revision,'results':games}


def parse_nfl_csv(raw, season, revision, now, source_url=None):
    names = {v:k for k,v in TEAMS.items()}
    rows = []
    for row in csv.DictReader(StringIO(raw)):
        if row.get('season') != str(season) or row.get('game_type') != 'REG':
            continue
        if not row.get('home_score') or not row.get('away_score'):
            continue
        tip = nfl_kickoff(row)
        if not tip or tip > now-timedelta(hours=4):
            continue
        home,away = names.get(row.get('home_team')),names.get(row.get('away_team'))
        event = row.get('game_id','')
        if not home or not away or not re.fullmatch(rf'{season}_[0-9]{{2}}_[A-Z]{{2,3}}_[A-Z]{{2,3}}',event):
            raise ValueError('Unrecognized NFL result identity.')
        if event.split('_')[2:] != [row['away_team'],row['home_team']]:
            raise ValueError('NFL result team identity mismatch.')
        rows.append({'eventId':'nflverse:'+event,'home':home,'away':away,'kickoff':tip.astimezone(timezone.utc).isoformat(),
                     'homeScore':int(row['home_score']),'awayScore':int(row['away_score'])})
    return build_packet(rows,'nfl',season,source_url or f'https://github.com/nflverse/nfldata/blob/{revision}/data/games.csv',revision,now)


def parse_basketball_csv(raw, league, season, now):
    """Import a reviewed normalized export from an authorized provider.
    Team names must already exactly match the Juju team identity.
    The operator must verify the export, not rename or guess opponents.
    """
    if league not in SOURCE_URLS:
        raise ValueError('Basketball league required.')
    rows=[]
    for row in csv.DictReader(StringIO(raw)):
        if row.get('status') != 'final':
            continue
        tip=timestamp(row.get('kickoff'))
        if not tip or season_for(league,tip)!=season:
            continue
        rows.append({'eventId':row['eventId'],'home':row['home'],'away':row['away'],'kickoff':tip.isoformat(),
                     'homeScore':int(row['homeScore']),'awayScore':int(row['awayScore'])})
    return build_packet(rows,league,season,SOURCE_URLS[league],sha256(raw.encode()).hexdigest(),now)


def _imported(db, league, season, cutoff):
    for item in db.recent(PROVIDER,f'{league}:{season}',4):
        at=timestamp(item.get('ingestedAt'))
        data=item.get('data') or {}
        if not at or at>cutoff or data.get('schemaVersion')!=1 or data.get('sample'):
            continue
        if data.get('league')!=league or data.get('season')!=season or data.get('source')!=SOURCES[league]:
            continue
        try:
            packet=build_packet(data['results'],league,season,data['sourceUrl'],data['sourceRevision'],at)
        except (ValueError,KeyError,TypeError):
            continue
        return packet['results'],packet['source'],packet['sourceUrl'],at.isoformat()
    return None


def _saved_finals(db, league, season, cutoff):
    # A bounded fallback, never mixed with imported sources (avoids cross-ID double-counts).
    candidates={}
    ambiguous=set()
    latest_observed=None
    for item in db.recent('odds-finals',league,32):
        at=timestamp(item.get('ingestedAt'))
        data=item.get('data') or {}
        if not at or at>cutoff or data.get('sample'):
            continue
        for row in data.get('results') or []:
            if not valid_result(row,league,season,cutoff):
                continue
            updated=timestamp(row.get('providerUpdatedAt'))
            tip=timestamp(row['kickoff'])
            if not updated or not tip < updated <= at:
                continue
            ident=(row['home'],row['away'],tip)
            event=row['eventId']
            prior=candidates.get(event)
            if prior and (prior[0]!=ident or (prior[1]==updated and (prior[2]['homeScore'],prior[2]['awayScore'])!=(row['homeScore'],row['awayScore']))):
                ambiguous.add(event)
            if not prior or updated>prior[1]:
                candidates[event]=(ident,updated,row)
            latest_observed=max(latest_observed,at) if latest_observed else at
    rows=[x[2] for event,x in candidates.items() if event not in ambiguous]
    # Duplicate identities or different source IDs on same matchup day are excluded.
    identities={}
    for row in rows:
        key=(timestamp(row['kickoff']).date(),*sorted((row['home'],row['away'])))
        identities.setdefault(key,[]).append(row)
    rows=[r[0] for r in identities.values() if len(r)==1]
    return rows,'The Odds API (saved finals)',ODDS_SOURCE,latest_observed.isoformat() if latest_observed else None


def team_history(db, game, now):
    """Only descriptive score history available before the matchup; no lookahead."""
    league=game.get('league')
    tip=timestamp(game.get('kickoff'))
    if league not in LEAGUES or not tip or game.get('sample'):
        return {'state':'unavailable','coverageComplete':False}
    cutoff=min(now,tip)
    season=season_for(league,tip)
    dataset=_imported(db,league,season,cutoff) or _saved_finals(db,league,season,cutoff)
    rows,source,url,observed=dataset
    teams={}
    for side in ('away','home'):
        name=game.get(side)
        matches=[]
        for row in sorted(rows,key=lambda r:(r['kickoff'],r['eventId']),reverse=True):
            if not valid_result(row,league,season,cutoff):
                continue
            if name not in (row['home'],row['away']):
                continue
            home=row['home']==name
            points=row['homeScore'] if home else row['awayScore']
            allowed=row['awayScore'] if home else row['homeScore']
            matches.append({'eventId':row['eventId'],'kickoff':row['kickoff'],
                            'opponent':row['away'] if home else row['home'],'points':points,'allowed':allowed})
        teams[side]={'name':name,'totalSaved':len(matches),'games':matches[:MAX_TEAM_ROWS]}
    return {'state':'available' if any(t['games'] for t in teams.values()) else 'unavailable',
            'season':season,'source':source,'sourceUrl':url,'observedAt':observed,
            'coverageComplete':False,'teams':teams}


def main():
    parser=argparse.ArgumentParser(description='Build an offline validated history packet; explicit staging apply only.')
    parser.add_argument('--league',choices=LEAGUES,required=True)
    parser.add_argument('--season',type=int,required=True,help='Starting year of season')
    parser.add_argument('--input',required=True)
    parser.add_argument('--revision',help='Pinned nflverse commit SHA (NFL only)')
    parser.add_argument('--output',required=True)
    parser.add_argument('--apply-staging',action='store_true',help='Explicitly append to the Juju staging schema with an authorized runtime connection.')
    args=parser.parse_args()
    raw=Path(args.input).read_text(encoding='utf-8-sig')
    now=utcnow()
    packet=parse_nfl_csv(raw,args.season,args.revision,now) if args.league=='nfl' else parse_basketball_csv(raw,args.league,args.season,now)
    Path(args.output).write_text(json.dumps(packet,allow_nan=False),encoding='utf-8')
    print(f"Validated {len(packet['results'])} {args.league} results.")
    if args.apply_staging:
        if os.getenv('JUJU_DB_SCHEMA')!='juju_staging_v1' or not os.getenv('DATABASE_URL'):
            parser.error('Apply requires the approved Juju staging schema and runtime database connection.')
        db=open_store(initialize=False)
        if db.private_schema!='juju_staging_v1' or db.backend!='postgres':
            parser.error('Refusing non-staging or non-PostgreSQL import.')
        target=f'{args.league}:{args.season}'
        previous=db.latest(PROVIDER,target)
        if previous and previous.get('data')==packet:
            print('Matching immutable packet already stored.')
        else:
            db.save(PROVIDER,target,packet,now)
            print('Staging history packet appended.')
    else:
        print('No data written to storage.')

if __name__=='__main__':
    main()
