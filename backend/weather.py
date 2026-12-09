"""Forecast importer for an independently verified event venue (no odds calls)."""
from datetime import timedelta
import json
import re
from urllib.parse import urlsplit

from .evidence import evidence, num, source
from .providers import request, timestamp


def interval(value):
    start, _, length = value.partition('/')
    m = re.fullmatch(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?', length)
    start = timestamp(start)
    if not start or not m:
        return None
    d,h,mins=(int(x or 0) for x in m.groups())
    return start,start+timedelta(days=d,hours=h,minutes=mins)


def speed_at(field, kickoff):
    units=field.get('uom','').rsplit(':',1)[-1]
    conversion={'km_h-1':.621371,'m_s-1':2.23694,'mi_h-1':1}.get(units)
    if conversion is None:
        raise ValueError('NWS forecast units not supported.')
    for run in field.get('values',[]):
        t=interval(run['validTime'])
        v=run.get('value')
        if t and t[0] <= kickoff < t[1] and v is not None:
            return round(num(v,0,250)*conversion,1)
    raise ValueError('NWS does not have a wind/gust forecast for kickoff.')


def lookup(config, kickoff, now, transport=request):
    lat,lon=num(config.get('latitude'),-90,90),num(config.get('longitude'),-180,180)
    exposure=config.get('roof')
    if exposure not in ('outdoor','open'):
        raise ValueError('Enable wind only for a separately verified outdoor or open-roof venue.')
    roof_url=source(config.get('roofUrl'))
    point=f'https://api.weather.gov/points/{lat:.4f},{lon:.4f}'
    def get(url):
        raw,_=transport(url,{'User-Agent':'juju-research/0.1','Accept':'application/geo+json'})
        return json.loads(raw)['properties']
    grid=get(point).get('forecastGridData','')
    u=urlsplit(grid)
    if u.scheme!='https' or u.netloc!='api.weather.gov' or u.query or u.fragment or not re.fullmatch(r'/gridpoints/[A-Z]{3}/\d+,\d+',u.path):
        raise ValueError('Unexpected NWS forecast URL.')
    props=get(grid)
    updated=timestamp(props.get('updateTime'))
    if not updated or not now-timedelta(hours=12) <= updated <= now:
        raise ValueError('NWS forecast update time could not be verified.')
    return {'kind':'weather','windMph':speed_at(props['windSpeed'],kickoff),'gustMph':speed_at(props['windGust'],kickoff),
            'roof':exposure,'roofUrl':roof_url,'url':grid,'observedAt':updated.isoformat(),
            'validThrough':min(kickoff,updated+timedelta(hours=12)).isoformat()}


def collect_weather(db, event, config, now, transport=request):
    if not isinstance(config,dict):
        raise ValueError('Provide a verified venue configuration.')
    q=None
    for market in ('totals','spreads'):
        snap=db.latest('odds',f'nfl:{market}')
        q=next((q for q in snap['data']['quotes'] if q['eventId']==event),None) if snap else None
        if q:
            break
    if not q or timestamp(q['kickoff']) <= now or q['home'] != config.get('home') or q['away'] != config.get('away') or q['kickoff'] != config.get('kickoff'):
        raise ValueError('Venue configuration does not match the current pregame event.')
    kickoff=timestamp(q['kickoff']); teams=[q['away'],q['home']]
    item=lookup(config,kickoff,now,transport)
    row=evidence(item,teams,'nfl',kickoff,now)
    row['weatherMetrics']={k:item[k] for k in ('windMph','gustMph','roof')}
    prev=db.latest('verified-context',f'nfl:{event}')
    previous=prev['data']['entries'] if prev and prev['data']['teams']==teams and prev['data']['kickoff']==q['kickoff'] else []
    prior=next((p for p in previous if p['kind']=='weather' and p.get('weatherMetrics',{}).get('roof')==item['roof']
                and p['url']==row['url'] and p['secondaryUrl']==row['secondaryUrl']),None)
    if prior and timestamp(row['observedAt'])>timestamp(prior['observedAt']):
        prior_gust=prior['weatherMetrics']['gustMph']
        if abs(item['gustMph']-prior_gust)>=5:
            row['detail']+=f" Previous saved forecast had gusts to {prior_gust:g} mph."
    others=[p for p in previous if p['kind']!='weather']
    db.save('verified-context',f'nfl:{event}',{'kickoff':q['kickoff'],'teams':teams,'entries':[*others[:11],row]},now)
