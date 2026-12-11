"""Private Juju research home, rendered from an agent run without additional provider calls."""
from argparse import ArgumentParser
from collections import defaultdict
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .agent_writeup import BOOK_NAMES, narrative
from .providers import timestamp

SPORTS={'nfl':'NFL','nba':'NBA','ncaab':'College basketball'}
ET=ZoneInfo('America/New_York')
CSS="""
@font-face{font-family:DM;src:url('/fonts/dm-sans-latin.woff2') format('woff2');font-weight:100 900;font-display:swap}
*{box-sizing:border-box}html{color-scheme:dark}:root{--ink:#f2f5f0;--dim:#b8c3ba;--accent:#cef4a3;--line:#344039}body{margin:0;background:#101411;color:var(--ink);font:1rem/1.48 DM,system-ui,sans-serif}
main{max-width:36rem;margin:auto;padding:1.1rem clamp(.8rem,4.5vw,1.5rem) 3rem}a{color:var(--accent);text-underline-offset:.18em}button,summary,a{touch-action:manipulation}button:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:1rem}.brand{font-size:1.7rem;font-weight:680;letter-spacing:-.09em}.demo{font-size:.875rem}
h1,h2,h3,p{margin:0}h1{font-size:clamp(1.9rem,8vw,2.6rem);line-height:1.09;font-weight:640;letter-spacing:-.05em}h2{font-size:1.28rem;line-height:1.2;font-weight:620}h3{font-size:1rem;font-weight:630}
.kicker,.muted,.stamp{color:var(--dim);font-size:.875rem}.kicker{letter-spacing:.07em;margin-bottom:.35rem}.hero p{margin-top:.47rem}.state{font-size:.94rem}
nav{display:flex;gap:.38rem;flex-wrap:wrap;margin:1.1rem 0}.filter{font:inherit;font-size:.875rem;border-radius:.52rem;padding:.54rem .7rem;border:1px solid var(--line);min-height:2.75rem;text-decoration:none;display:flex;align-items:center}
.filter[aria-current=true]{color:#142213;background:var(--accent);border-color:var(--accent);font-weight:650}section.panel{margin-top:1.1rem;scroll-margin-top:1rem}.panel h2{margin-bottom:.45rem}
.match{border:1px solid var(--line);margin:.55rem 0;border-radius:.7rem;background:#181f1a}.match summary{padding:.68rem .77rem;cursor:pointer;min-height:2.9rem}.match summary::marker{color:var(--accent)}
.match summary .name{font-weight:620}.match summary .sub{display:block;padding-left:.9rem;margin-top:.22rem}.match-body{padding:.35rem .8rem .9rem;border-top:1px solid var(--line)}.brief{margin:.7rem 0}.brief p{margin-top:.23rem;font-size:.94rem;color:#dce3db}.sources{font-size:.875rem;display:inline-flex;flex-wrap:wrap;gap:.5em}
table{border-collapse:collapse;width:100%;margin:.5rem 0;table-layout:fixed;text-align:left}th,td{padding:.42rem .2rem;border-bottom:1px solid var(--line);font-size:.88rem;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
footer{border-top:1px solid var(--line);margin-top:1.65rem;padding-top:.7rem;font-size:.875rem;color:var(--dim)}.verdict{color:#ebd8a9}.end{margin-top:.9rem}
"""
JS="""<script>
const nav=[...document.querySelectorAll('.filter')], view=[...document.querySelectorAll('.panel')];
function choose(id){if(!view.some(p=>p.id===id))return;view.forEach(p=>p.hidden=p.id!==id);nav.forEach(a=>{if(a.hash==='#'+id)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current');});}
nav.forEach(a=>a.addEventListener('click',e=>{e.preventDefault();history.replaceState(null,'',a.hash);choose(a.hash.slice(1));}));
choose(view.some(p=>p.id===location.hash.slice(1))?location.hash.slice(1):view.find(p=>p.querySelector('.match'))?.id||'nfl');
function age(){document.querySelectorAll('[data-tip]').forEach(x=>{let t=Date.parse(x.dataset.tip);if(Number.isFinite(t)&&Date.now()>=t)x.textContent='Pregame archive · no final in this report';});}
age();setInterval(age,60000);
</script>"""


def esc(x):
    return escape(str(x),quote=True)


def time(x):
    t=timestamp(x)
    return ('<time datetime="'+esc(x)+'">'+esc(t.astimezone(ET).strftime('%a, %b %-d · %-I:%M %p ET'))+'</time>'
            if t else 'Not recorded')


def sources(urls):
    names={'the-odds-api.com':'Odds feed','www.nfl.com':'NFL injury report',
           'www.nba.com':'Official NBA game page','official.nba.com':'Official NBA report','ak-static.cms.nba.com':'Official NBA report','api.weather.gov':'NWS forecast'}
    links=[]
    for u in dict.fromkeys(urls):
        p=urlsplit(u)
        if p.scheme=='https' and p.hostname:
            links.append(f'<a href="{esc(u)}">{esc(names.get(p.hostname,p.hostname))}</a>')
    return '<span class="sources">'+' '.join(links)+'</span>' if links else ''


def reasoning(row):
    return ''.join(f'<div class="brief"><h3>{esc(b["title"])}</h3><p>{esc(b["text"])}</p>{sources(b["sources"])}</div>'
                   for b in row.get('writeup') or narrative(row))


def matchup(row):
    stamp=f'<span data-tip="{esc(row.get("researchCutoff") or row["kickoff"])}">Saved pregame research</span>'
    name=f'{row["away"]} at {row["home"]}'
    out=[f'<details class="match"><summary><span class="name">{esc(name)}</span><span class="sub muted">{stamp}</span></summary>',
         '<div class="match-body"><p class="brief"><strong class="verdict">Pass</strong> · No proven edge at the recorded prices.</p>']
    match_time=time(row.get('officialTip') or row['kickoff'])
    out.append(f'<p class="stamp">Scheduled start {match_time}<br>Quotes saved {time(row["savedAt"])}</p>')
    blocks=row.get('writeup') or narrative(row)
    def priority(block):
        title=block['title']
        return 0 if title.endswith('what could change the matchup') else 1 if title=='What changed' else 2
    out.append(reasoning({**row,'writeup':sorted(blocks,key=priority)}))
    offers=defaultdict(dict)
    for q in row['offers']:
        offers[q['bookKey']][q['selection']]=f'{q["line"]:+g} ({q["odds"]:+d})'
    out.append('<details class="end"><summary>Compare saved offers</summary><table aria-label="Saved spread prices">'
               f'<thead><tr><th scope="col">Book</th><th scope="col">{esc(row["away"])}</th><th scope="col">{esc(row["home"])}</th></tr></thead><tbody>')
    for book,p in offers.items():
        out.append(f'<tr><th scope="row">{esc(BOOK_NAMES.get(book,book))}</th><td>{esc(p.get(row["away"],"Not recorded"))}</td><td>{esc(p.get(row["home"],"Not recorded"))}</td></tr>')
    out.append('</tbody></table></details>')
    if row['home']=='New England Patriots' and row['away']=='Minnesota Vikings' and row['kickoff'][:10]=='2026-12-11':
        out.append('<p class="end"><a href="/agent-patriots.html">Open the detailed Patriots case</a></p>')
    return ''.join(out)+'</div></details>'


def final(row):
    offer=row['offers'][0]
    line=f'{offer["away"]} {offer["awayScore"]}, {offer["home"]} {offer["homeScore"]}'
    bits=[f'<details class="match"><summary><span class="name">{esc(line)}</span><span class="sub muted">Verified final · recorded spreads graded</span></summary><div class="match-body">']
    for q in row['offers']:
        payout=f' ({q["odds"]:+d})' if 'odds' in q else ''
        bits.append(f'<p>{esc(q["selection"])} {q["line"]:+g}{payout} · {esc(BOOK_NAMES.get(q["bookKey"],q["bookKey"]))} · <strong>{esc(q["settlement"])}</strong></p>')
    if row.get('decision'):
        bits.append('<details><summary>Saved pregame reasoning</summary><p class="stamp">Pass · frozen before the game</p>'
                    +reasoning(row['decision'])+'</details>')
    return ''.join(bits)+f'<p class="stamp">Quotes saved {time(offer["capturedAt"])} · {sources([offer["resultSourceUrl"]])}</p></div></details>'


def render(report):
    if report.get('recommendationsEnabled') is not False:
        raise ValueError('This research-only view cannot publish active picks.')
    total=sum(len(x['decisions']) for x in report['leagues'].values())
    grades=sum(len(x.get('recentGrades',x['settlements'])) for x in report['leagues'].values())
    grade_text=(f' · {grades} graded saved research '+('record' if grades==1 else 'records')) if grades else ' · No finals graded in this report'
    is_live=report.get('mode')=='live'
    mode='Scheduled research run' if is_live else 'Replay of real saved data'
    out=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Juju · Research</title><style>{CSS}</style><main>',
         '<header><div class="brand">juju.</div><a class="demo" href="/demo.html">Sample demo</a></header>',
         '<div class="hero"><p class="kicker">PRIVATE RESEARCH BETA</p><h1>Saved research</h1>'
         '<p class="state">See what Juju found, the offers it checked, and why it passed.</p>'
         f'<p class="stamp">{mode} · {time(report["startedAt"])}<br>{total} matchup briefs{grade_text}. Saved, not live.</p></div>']
    out.append('<nav aria-label="League">'+''.join(f'<a class="filter" href="#{k}">{title}</a>' for k,title in SPORTS.items())+'</nav>')
    for league,title in SPORTS.items():
        group=report['leagues'][league]
        out.append(f'<section class="panel" id="{league}"><h2>{title}</h2>')
        for warning in group.get('warnings',[]):
            out.append(f'<p class="muted">{esc(warning)}</p>')
        for row in sorted(group['decisions'],key=lambda r:r['kickoff']):
            out.append(matchup(row))
        if not group['decisions']:
            out.append('<p class="muted">No eligible pregame matchups in this report.</p>')
        archive=group.get('recentGrades',group['settlements'])
        if archive:
            out.append('<h2 class="end">Recently graded research</h2>')
            out.extend(final(x) for x in archive)
        if group['stillPending']:
            out.append(f'<p class="muted end">{group["stillPending"]} prior research records without a verified final.</p>')
        out.append('</section>')
    out.append('<footer><a href="/saved-today.html">Full saved spreads</a> · <a href="/agent-patriots.html">Detailed Patriots case</a><p>Juju does not place bets. A better price does not establish an edge.</p></footer></main>'+JS+'</html>')
    return '\n'.join(out)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('report',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(render(json.loads(a.report.read_text(encoding='utf-8'))),encoding='utf-8')


if __name__=='__main__':
    main()
