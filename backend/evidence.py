"""Import editor-verified, timestamped evidence; do not turn it into an adjusted probability."""
import json
import math
from datetime import timedelta
from urllib.parse import urlsplit

from .providers import timestamp


def text(value, limit=140):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c)<32 for c in value):
        raise ValueError('Invalid evidence label or detail.')
    return value.strip()


def num(value, low, high):
    if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Invalid evidence number.')
    return value


def source(value):
    s=urlsplit(text(value, 350))
    if s.scheme!='https' or not s.hostname or s.username or s.password or s.query or s.fragment or s.port or not s.hostname.isascii() or '\\' in value:
        raise ValueError('Use a public HTTPS source URL without tracking or credentials.')
    if not any(s.hostname == root or s.hostname.endswith('.'+root) for root in (
        'nfl.com','patriots.com','gillettestadium.com','nba.com','ncaa.com','kenpom.com','espn.com','weather.gov','noaa.gov','vsin.com','github.com','draftkings.com','fanduel.com','betmgm.com',
        'nflverse.com','circasports.com','ncaa.org','secsports.com','theacc.com'
    )):
        raise ValueError('Use an approved source domain; add new source domains after review.')
    return s.geturl()


def evidence(entry, teams, league, kickoff, now):
    kind = entry.get('kind')
    url = source(entry.get('url'))
    at, until = (timestamp(entry.get(k)) for k in ('observedAt','validThrough'))
    if not at or not until or not now-timedelta(days=1) <= at <= now < until <= min(kickoff,at+timedelta(hours=24)):
        raise ValueError('Require a recent pregame observation and an expiration by kickoff.')
    team = entry.get('team')
    if team is not None and team not in teams:
        raise ValueError('Evidence team must match the provider matchup.')
    if kind == 'availability':
        status = entry.get('status')
        allowed = {'Out','Doubtful','Questionable','Probable','Available'}
        if league == 'ncaab':
            allowed.add('Game Time Decision')
        if team not in teams or not isinstance(status, str) or status not in allowed:
            raise ValueError('Invalid player, team, or game designation.')
        player=text(entry.get('player'),70)
        detail=f"{player} ({team}) · {status}."
        title='Player availability'
    elif kind == 'rest':
        a,b=(num(entry.get(k),0,240) for k in ('awayHours','homeHours'))
        title='Rest and schedule'
        detail=f'{teams[0]}: {a:g}h since previous start. {teams[1]}: {b:g}h. Based on game starts, not time off court.'
    elif kind == 'weather' and league == 'nfl':
        roof=entry.get('roof')
        if roof not in ('outdoor','open','closed','unknown'):
            raise ValueError('Invalid venue exposure.')
        title='Kickoff weather'
        if roof in ('closed','unknown'):
            detail=f'Roof status: {roof}. Do not use outdoor wind to adjust this game.'
        else:
            speed,gust=(num(entry.get(k),0,130) for k in ('windMph','gustMph'))
            if gust < speed:
                raise ValueError('Gusts cannot be below sustained wind.')
            detail=f'Kickoff forecast: {speed:g} mph sustained, gusts to {gust:g} mph. Venue: {roof}.'
            # Require a separate verified venue/roof source before using outdoor exposure.
            entry = {**entry, 'secondaryUrl': source(entry.get('roofUrl'))}
    elif kind == 'splits':
        if entry.get('rightsVerified') is not True or team not in (*teams, 'Over', 'Under') or entry.get('market') not in ('spreads','totals'):
            raise ValueError('Splits require licensed use, one sportsbook and a matching side/market.')
        if (entry['market']=='totals') != (team in ('Over','Under')):
            raise ValueError('Splits side and market do not match.')
        tickets,dollars=(num(entry.get(k),0,100) for k in ('ticketsPct','handlePct'))
        title='Tickets vs. dollars'
        detail=f"{text(entry.get('book'),38)} {entry['market']} · {team}: {tickets:g}% of tickets, {dollars:g}% of dollars. This does not identify who placed them."
    elif kind == 'venue':
        if entry.get('site') not in ('neutral','home'):
            raise ValueError('Invalid venue type.')
        title='Venue'
        detail=f"{text(entry.get('venue'),80)} · {entry['site']} site."
    else:
        raise ValueError('Unsupported evidence type.')
    return {'kind': kind,'title':title,'detail':detail,'url':url,
            'secondaryUrl':entry.get('secondaryUrl') if kind=='weather' and entry.get('roof') in ('outdoor','open') else None,
            'market':entry.get('market') if kind=='splits' else None,
            'observedAt':at.isoformat(),'validThrough':until.isoformat(),
            **({'team':team,'player':player,'status':status} if kind=='availability' else {})}


def ingest(db, league, event, payload, now):
    if not isinstance(payload,list) or not 1 <= len(payload) <= 12 or not all(isinstance(row,dict) for row in payload):
        raise ValueError('Provide a list of one to twelve evidence records.')
    q = None
    for market in ('spreads','totals'):
        snap=db.latest('odds',f'{league}:{market}')
        if snap:
            q=next((row for row in snap['data']['quotes'] if row['eventId']==event),None)
        if q:
            break
    if not q or timestamp(q['kickoff']) <= now:
        raise ValueError('Collect the exact pregame matchup before adding context.')
    kickoff=timestamp(q['kickoff'])
    data={'kickoff':q['kickoff'],'teams':[q['away'],q['home']],
          'entries':[evidence(row,(q['away'],q['home']),league,kickoff,now) for row in payload]}
    target=f'{league}:{event}'
    if league == 'ncaab':
        save_college_update(db,target,data,now)
    else:
        db.save('verified-context',target,data,now)


def save_college_update(db,target,data,now):
    def key(row):
        if row.get('kind')=='availability' and row.get('player') and row.get('team'):
            return ('availability',row['team'],row['player'].casefold())
        return None

    incoming=data['entries']
    keys=[k for row in incoming if (k:=key(row))]
    if len(set(keys)) != len(keys):
        raise ValueError('Duplicate player in the same college update.')
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        prior=conn.execute("SELECT at,body FROM snapshots WHERE provider='verified-context' AND target=? ORDER BY id DESC LIMIT 1",
                           (target,)).fetchone()
        by_player={}
        context=[]
        replaced={row['kind'] for row in incoming if row['kind']!='availability'}
        if prior:
            prior_at=timestamp(prior[0])
            if not prior_at or prior_at>now:
                raise ValueError('College update cannot precede the previous recording.')
            saved=json.loads(prior[1])
            if saved['teams']==data['teams'] and timestamp(saved['kickoff'])==timestamp(data['kickoff']):
                for row in saved['entries']:
                    valid=timestamp(row.get('validThrough'))
                    if not valid or now>=valid:
                        continue
                    row={**row,'recordedAt':row.get('recordedAt') or prior_at.isoformat()}
                    if k:=key(row):
                        by_player[k]=row
                    elif row['kind']!='availability' and row['kind'] not in replaced:
                        context.append(row)
        for row in incoming:
            row={**row,'recordedAt':now.isoformat()}
            if k:=key(row):
                old=by_player.get(k)
                if not old or timestamp(old['observedAt']) <= timestamp(row['observedAt']):
                    by_player[k]=row
            else:
                context.append(row)
        entries=[*by_player.values(),*context]
        if len(entries)>64:
            raise ValueError('Too many unexpired college entries; review the source bundle.')
        data={**data,'entries':entries}
        conn.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                     ('verified-context',target,now.isoformat(),json.dumps(data)))
