"""Phone-first presentation for one automatically generated Juju matchup brief."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import sqlite3

from .agent_writeup import BOOK_NAMES
from .briefing import break_even
from .providers import quote_status, timestamp

ET=ZoneInfo('America/New_York')

CSS="""
@font-face{font-family:DM;src:url('/fonts/dm-sans-latin.woff2') format('woff2');font-weight:100 900;font-display:swap}
:root{color-scheme:dark;--bg:#101311;--panel:#181c19;--ink:#f4f7f2;--muted:#b8c0b9;--line:#323a34;--lime:#d4f2ae}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:1rem/1.48 DM,system-ui,sans-serif}
main{max-width:34rem;margin:auto;padding:1rem clamp(.875rem,4.1vw,1.5rem) 2.75rem}
a{color:var(--lime);text-underline-offset:3px}a:focus-visible,summary:focus-visible{outline:2px solid var(--lime);outline-offset:4px}
header{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:1rem}.brand{font-size:1.65rem;letter-spacing:-.095em;color:var(--ink);font-weight:660;text-decoration:none}
header a:last-child{font-size:.875rem}.eyebrow,.muted,caption{color:var(--muted)}.eyebrow{font-size:.875rem;margin:0 0 .25rem}.tag{display:inline-block;padding:.26rem .55rem;border:1px solid #6b644e;background:#26231b;color:#f2dfaa;border-radius:.42rem;font-size:.875rem}
h1,h2,h3,p{margin:0}h1{font-size:clamp(1.62rem,7vw,2.15rem);line-height:1.08;letter-spacing:-.042em;font-weight:620}
h2{font-size:1.34rem;line-height:1.18;letter-spacing:-.027em;font-weight:610}h3{font-size:1rem;line-height:1.28;font-weight:630}
.match{display:flex;gap:.6rem;align-items:center}.marks{display:flex;flex:none;gap:3px}.marks img{width:1.75rem;height:1.75rem;object-fit:contain;border-radius:.36rem;background:#ecf0e8;padding:2px}.tip{margin-top:.35rem;font-size:.875rem}
.hero{margin-top:1rem;padding:.88rem 1rem;border:1px solid var(--line);border-radius:.85rem;background:var(--panel)}
.hero h2{margin-top:.44rem;font-size:1.66rem}.hero p{margin-top:.33rem}.hero .duel{font-variant-numeric:tabular-nums;color:var(--ink);font-size:.91rem}
.times{display:flex;flex-wrap:wrap;gap:.2rem .8rem;font-size:.875rem;color:var(--muted);margin-top:.65rem}time{font-variant-numeric:tabular-nums}.times span{display:flex;flex-wrap:wrap;column-gap:.27rem}
nav{display:flex;flex-wrap:wrap;gap:.4rem;margin-top:.65rem}nav a{border:1px solid var(--line);border-radius:.48rem;padding:.49rem .63rem;font-size:.875rem;text-decoration:none;min-height:2.5rem;display:flex;align-items:center}
section{margin-top:1.2rem;scroll-margin-top:1rem}
.note{color:var(--muted);font-size:.875rem;margin-top:.35rem}
.readline{color:var(--muted);font-size:.9rem;margin-top:.58rem}.readline a{color:inherit}
table{border-collapse:collapse;margin-top:.55rem;width:100%;font-variant-numeric:tabular-nums;table-layout:fixed}
th,td{text-align:left;padding:.55rem .35rem;border-bottom:1px solid var(--line);font-size:.94rem;vertical-align:top}
thead th{color:var(--muted);font-size:.875rem;font-weight:480}td strong{font-weight:635}
.price{display:block;color:var(--muted);font-size:.875rem}
.explanation{padding:.72rem .8rem;border-radius:.56rem;border-left:2px solid var(--lime);background:#20261e;margin-top:.7rem}
.explanation p{margin-top:.25rem}.divider{border-top:1px solid var(--line)}
.fact{display:grid;grid-template-columns:1fr auto;gap:.25rem .55rem;padding:.65rem 0;border-bottom:1px solid var(--line)}
.fact p{grid-column:1/-1;color:var(--muted);font-size:.94rem}.fact a{font-size:.875rem}
.fact-time{font-size:.875rem;margin-top:.45rem;color:var(--muted)}
summary{cursor:pointer;min-height:2.5rem;padding:.6rem 0;font-weight:560}details{margin-top:.6rem;border-block-start:1px solid var(--line)}
.chart{margin-top:.45rem}.chart svg{width:100%;height:auto;display:block}.ticks{padding:0;margin:.3rem 0 0;list-style:none;display:flex;flex-wrap:wrap;gap:4px 14px}
.ticks li{font-size:.875rem;color:var(--muted);font-variant-numeric:tabular-nums}footer{color:var(--muted);font-size:.875rem;margin-top:1.4rem}
@media(max-width:360px){.marks img{width:1.48rem;height:1.48rem}nav{gap:.27rem}nav a{padding-inline:.45rem}th,td{padding-inline:.25rem}}
"""


def esc(v):
    return escape(str(v),quote=True)


def clock(v):
    dt=timestamp(v)
    return dt.astimezone(ET).strftime('%-I:%M %p ET') if dt else 'not recorded'


def time_tag(v, full=False, weekday=False):
    dt=timestamp(v)
    if not dt:
        return 'Not recorded'
    layout='%a, %b %-d · %-I:%M %p ET' if full else '%a %-I:%M %p' if weekday else '%-I:%M %p ET'
    display=dt.astimezone(ET).strftime(layout)
    return f'<time datetime="{esc(v)}">{esc(display)}</time>'


def source(url, label):
    u=urlsplit(url or '')
    return f'<a href="{esc(url)}">{esc(label)}</a>' if u.scheme=='https' and u.hostname else ''


def halfpoint_pair(row):
    picks={}
    for q in sorted(row['offers'],key=lambda a:break_even(a['odds'])):
        if q['line'] > 0:
            picks.setdefault((q['selection'],q['line']),q)
    for (team,points), larger in sorted(picks.items(),key=lambda item:item[0][1]):
        if points%1==0 and (team,points-.5) in picks:
            return picks[team,points-.5],larger
    return None


def capture_history(db_path, row, book_key, team):
    saved=timestamp(row['savedAt'])
    start=timestamp(row['kickoff'])
    path=Path(db_path).resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(path,uri=True)) as db:
        rows=db.execute("SELECT at,body FROM snapshots WHERE provider='odds' AND target=? ORDER BY at",
                        (row['league']+':spreads',))
        snapshots=[(timestamp(at), json.loads(body)) for at,body in rows if
                   timestamp(at) and saved-timedelta(hours=24)<=timestamp(at)<=saved]
    result=[]
    for dt, snapshot in snapshots:
        choices=[q for q in snapshot['quotes'] if q['eventId']==row['eventId'] and q['bookKey']==book_key
                and q['selection']==team and q['market']=='Spread' and q['home']==row['home'] and q['away']==row['away']
                and timestamp(q['kickoff'])==start and quote_status(q,dt)=='current']
        if len(choices)!=1:
            continue
        q=choices[0]
        if result and (timestamp(q['providerUpdatedAt'])<=timestamp(result[-1]['providerUpdatedAt']) or
                       (q['line'],q['odds'])==(result[-1]['line'],result[-1]['odds'])):
            continue
        result.append({**q,'capturedAt':dt.isoformat()})
    return result


def render_history(history, q, nickname):
    matching=bool(q and history and all(t['line']==q['line'] for t in history) and history[-1]['odds']==q['odds'])
    if not matching or len(history)<2:
        return '<p class="note">No verified same-line price history to chart for this offer.</p>'
    points=history if len(history)<=6 else [history[0],*history[-5:]]
    values=[break_even(t['odds']) for t in points]
    span=max(values)-min(values)
    times=[timestamp(t['capturedAt']) for t in points]
    hours=(times[-1]-times[0]).total_seconds()
    coords=[(18+284*(t-times[0]).total_seconds()/hours, 72-46*(max(values)-v)/span if span else 48)
            for t,v in zip(times,values)] if hours else []
    poly=' '.join(f'{x:.1f},{y:.1f}' for x,y in coords)
    dots=''.join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#d4f2ae"/>' for x,y in coords)
    caption=f"{BOOK_NAMES.get(q['bookKey'],q['bookKey'])} · {nickname} {q['line']:+g}"
    ticks=''.join(f'<li>{time_tag(t["capturedAt"],weekday=True)} <strong>{t["odds"]:+d}</strong></li>' for t in points)
    chart=(f'<svg viewBox="0 0 320 87" role="img" aria-label="{esc(caption)} saved payout trend; exact prices listed below.">'
           f'<path d="M18 79 H302" stroke="#323a34"/><polyline fill="none" stroke="#b7d799" stroke-width="1.6" stroke-dasharray="4 5" points="{poly}"/>{dots}</svg>')
    return (f'<details><summary>Saved price trend</summary><div class="chart"><strong>{esc(caption)}</strong>{chart}'
            f'<ul class="ticks">{ticks}</ul><p class="note">Times Eastern. Higher means better payout at the same spread. Only the dots are observed prices.</p></div></details>')


def render(row, checked, history=()):
    is_pats=row['home']=='New England Patriots' and row['away']=='Minnesota Vikings'
    away,home=('Vikings','Patriots') if is_pats else (row['away'],row['home'])
    title=f'{away} at {home}'
    pair=halfpoint_pair(row)
    q=pair[0] if pair else None
    quote_team=home if q and q['selection']==row['home'] else away
    bybook=defaultdict(dict)
    for quote in row['offers']:
        bybook[quote['bookKey']][quote['selection']]=quote
    marks=('<span class="marks" aria-hidden="true"><img src="/team-marks/minnesota-vikings.png" alt="">'
           '<img src="/team-marks/new-england-patriots.png" alt=""></span>') if is_pats else ''
    status=[e for e in row['evidence'] if e['kind']=='availability']
    weather=next((e for e in row['evidence'] if e['kind']=='weather'),None)
    market=row.get('moves',[])
    offer_counts=len(bybook)
    guide='The verified evidence doesn’t show either side is mispriced.'
    offer_summary=(f'<p class="duel"><strong>{esc(quote_team)} {pair[0]["line"]:+g}</strong> ({pair[0]["odds"]:+d}) vs. '
                   f'<strong>{pair[1]["line"]:+g}</strong> ({pair[1]["odds"]:+d})</p>') if pair else ''
    key_status=' · '.join(f'{e["detail"].split(" (")[0]} out' for e in status if e['detail'].endswith(' · Out'))
    if len(key_status)>82:
        key_status=' · '.join(key_status.split(' · ')[:2])
    reported=f'<p class="readline"><a href="#evidence">{esc(key_status)} · Official report</a></p>' if key_status else ''
    watch=(f'Recheck the official inactives and whether {quote_team} {pair[1]["line"]:+g} is still available. '
           f'If only {pair[0]["line"]:+g} remains, a {pair[1]["line"]:g}-point loss no longer pushes. Neither change alone creates a pick.') if pair else (
               'Recheck the official lineup and the exact quote. A better payout alone isn’t a reason to bet.')
    display=('No proven edge' if row['verdict']=='pass' else 'Research only')
    bits=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
          f'<meta name="robots" content="noindex,nofollow"><title>Juju · {esc(title)}</title><style>{CSS}</style><main>'
          '<header><a class="brand" href="/">juju.</a><a href="/saved-today.html">Saved slate</a></header>'
          f'<p class="eyebrow">{esc(row["league"].upper())} · PREGAME RESEARCH</p>'
          f'<div class="match">{marks}<h1>{esc(title)}</h1></div>'
          f'<p class="tip muted">Kickoff {time_tag(row["kickoff"],True)}</p>'
          f'<section class="hero" aria-labelledby="decision"><span class="tag">Pass</span><h2 id="decision">{display}</h2>'
          f'<p>{esc(guide)}</p>{offer_summary}</section>'
          '<div class="times"><span>Quotes saved '+time_tag(row['savedAt'])+'</span><span>Research checked '+time_tag(checked)+'</span><strong>Not live</strong></div>'
          f'{reported}<nav aria-label="Matchup sections"><a href="#offers">Offers</a><a href="#evidence">Evidence</a><a href="#watch">What to recheck</a></nav>'
          f'<section id="offers"><h2>Saved offers</h2><p class="note">{offer_counts} books · Pregame spread</p>'
          f'<table aria-label="Saved pregame spread offers"><thead><tr><th scope="col">Book</th><th scope="col">{esc(away)}</th><th scope="col">{esc(home)}</th></tr></thead><tbody>']
    for key,sides in bybook.items():
        def cell(team):
            o=sides.get(team)
            return f'<strong>{o["line"]:+g}</strong><span class="price">{o["odds"]:+d}</span>' if o else 'Not captured'
        bits.append(f'<tr><th scope="row">{esc(BOOK_NAMES.get(key,key))}</th><td>{cell(row["away"])}</td><td>{cell(row["home"])}</td></tr>')
    bits.append('</tbody></table>')
    if pair:
        a,b=pair
        tradeoff=(' The extra half-point pays less if it covers.' if break_even(b['odds'])>break_even(a['odds']) else '')
        bits.append(f'<div class="explanation"><h3>Why the half-point matters</h3><p>A {b["line"]:g}-point {esc(quote_team)} loss loses at <strong>{a["line"]:+g}</strong> but pushes at <strong>{b["line"]:+g}</strong>.{tradeoff}</p></div>')
    bits.append(render_history(history,q,quote_team))
    bits.append('</section><section id="evidence"><h2>What Juju verified</h2>')
    if status:
        for e in status:
            who, sep, state = e['detail'].partition(' · ')
            label='NFL injury report' if row['league']=='nfl' else 'Official injury report'
            bits.append(f'<div class="fact"><h3>{esc(who)}</h3><span>{esc(state) if sep else "Listed"}</span>'
                        f'<p>Official game status · {source(e.get("sourceUrl"),label)}</p></div>')
        bits.append('<p class="fact-time">Game designations are not the final inactive list or a confirmed depth chart.</p>')
    else:
        bits.append('<p class="note">No official player status could be verified for this matchup.</p>')
    if weather:
        m=weather.get('weatherMetrics') or {}
        text=(f'Wind about {m["windMph"]:.0f} mph, gusts about {m["gustMph"]:.0f} mph.'
              if all(isinstance(m.get(k),(int,float)) for k in ('windMph','gustMph')) else weather['detail'])
        bits.append(f'<div class="fact"><h3>Kickoff forecast</h3>{source(weather.get("sourceUrl"),"NWS")}<p>{esc(text)} Venue forecast, not an on-field reading.</p></div>')
    if market:
        block=next((b for b in row['writeup'] if b['title']=='What changed'),None)
        if block:
            bits.append(f'<div class="fact"><h3>Market change</h3><p>{esc(block["text"])}</p></div>')
    bits.append('</section><section id="watch"><h2>What to recheck</h2>'
                f'<p class="note">{esc(watch)}</p>'
                '<details><summary>What Juju did not establish</summary>'
                '<p class="muted">No validated matchup forecast or cover probability. Juju did not establish that injuries caused a line move or that either side is mispriced.</p></details></section>'
                '<footer>Generated by Juju from saved offers and verified reports. Research only.</footer></main></html>')
    return '\n'.join(bits)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('report',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--db',type=Path)
    args=p.parse_args()
    data=json.loads(args.report.read_text(encoding='utf-8'))
    cards=[d for group in data['leagues'].values() for d in group['decisions']]
    if len(cards)!=1:
        p.error('Provide one verified event write-up.')
    row=cards[0]
    pair=halfpoint_pair(row)
    trend=capture_history(args.db,row,pair[0]['bookKey'],pair[0]['selection']) if args.db and pair else []
    args.output.write_text(render(row,data['startedAt'],trend),encoding='utf-8')


if __name__=='__main__':
    main()
