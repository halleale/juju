"""Bounded NFL.com follow-up for a known game and named unresolved QB."""
import json
import re
from datetime import timedelta
from html import unescape
from html.parser import HTMLParser

from .providers import ProviderError, timestamp

REVIEWED={
 ('Chicago Bears','Miami Dolphins','2026-12-13T18:00:00Z'):(
     'https://www.nfl.com/news/nfl-week-14-injury-report-2026-season',
     'bears-at-dolphins-2026-reg-14','BEARS','DOLPHINS','1:00 p.m. ET','Malik Willis')
}


class Text(HTMLParser):
    def __init__(self,raw):
        super().__init__()
        self.parts=[]
        self.feed(raw)
    def handle_data(self,data):
        self.parts.append(data)


def reviewed_source(row):
    key=tuple(row.get(k) for k in ('away','home','kickoff'))
    spec=REVIEWED.get(key)
    if spec and any(e.get('team')==key[1] and e.get('player')==spec[-1] and
                    e.get('kind')=='availability' and e.get('position')=='QB' and
                    e.get('status') in ('Questionable','Doubtful') for e in row.get('evidence',[])):
        return spec
    return None


def confirm_qb_out(html,spec,tip,checked):
    url,slug,away_name,home_name,exact_time,player=spec
    if not tip or checked>=tip:
        return None
    versions=set()
    for raw in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>',html,re.S):
        try:
            article=json.loads(raw)
        except (ValueError,TypeError):
            continue
        if (isinstance(article,dict) and article.get('@type')=='NewsArticle' and
            'Week 14 injury report' in article.get('headline','')):
            versions.add(timestamp(article.get('dateModified')))
    if len(versions)!=1:
        return None
    updated=next(iter(versions))
    if not updated or not tip-timedelta(days=2)<=updated<=checked:
        return None
    links=list(re.finditer(r'<strong>WHEN:</strong>\s*<a\b[^>]*href="https://www\.nfl\.com/games/'+
                          re.escape(slug)+r'"[^>]*>([^<]+)</a>',html))
    if len(links)!=1 or ' '.join(unescape(links[0][1]).split())!=exact_time:
        return None
    section=html[links[0].end():]
    heads=list(re.finditer(r'<h3[^>]*>\s*([^<]+?)\s*</h3>',section))[:2]
    if len(heads)!=2 or [h[1] for h in heads]!=[away_name,home_name] or heads[-1].end()>6500:
        return None
    block=section[heads[-1].end():]
    listing=re.match(r'\s*<ul\b[^>]*>(.*?)</ul>',block,re.S)
    if not listing:
        return None
    findings=[]
    for item in re.findall(r'<li\b[^>]*>(.*?)</li>',listing[1],re.S):
        clean=' '.join(''.join(Text(item).parts).split())
        if re.search(r'\bQB '+re.escape(player)+r'\s*\(',clean):
            findings.append(clean.split(':',1)[0])
    if findings!=['OUT']:
        return None
    return {'player':player,'status':'Out','sourceUrl':url,'sourceUpdatedAt':updated.isoformat(),
            'checkedAt':checked.isoformat(),'starterConfirmed':False}


def follow_up(row,transport,clock):
    spec=reviewed_source(row)
    if not spec:
        return None
    try:
        raw,_=transport(spec[0])
        update=confirm_qb_out(raw.decode('utf-8'),spec,timestamp(row['kickoff']),clock())
    except (ProviderError, OSError, UnicodeError, ValueError):
        return None
    return {**update,'team':row['home']} if update else None


def current_evidence(row):
    """Overlay the presentation only. Keep the prior status in the frozen source rows."""
    updates={(x['team'],x['player']):x for x in row.get('nflLineupUpdates',[])}
    out=[]
    for e in row.get('evidence',[]):
        update=updates.get((e.get('team'),e.get('player')))
        out.append({**e,**update,'detail':f"{e['player']} · Out (NFL.com update)"} if update else e)
    return out
