"""Render an owner-only, read-only spread briefing from saved scans.

This renderer is offline: the collector, not the page, spends provider credits.
No provider response, credentials, live bet links or data endpoint is published.
"""
import argparse
import os
import re
from collections import defaultdict
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo
from html import escape
from pathlib import Path

from .nba_injuries import for_game as nba_injuries_for_game
from .analysis import analysis
from .briefing import public_findings
from .providers import quote_status, timestamp
from .store import Store, utcnow

LEAGUES = {'nfl': 'NFL', 'nba': 'NBA', 'ncaab': 'Men’s college'}
BOOKS = {'draftkings': 'DraftKings', 'fanduel': 'FanDuel', 'betmgm': 'BetMGM'}
MARKS = {'Minnesota Vikings':'minnesota-vikings', 'New England Patriots':'new-england-patriots',
         'Boston Celtics':'boston-celtics', 'New York Knicks':'new-york-knicks',
         'Duke Blue Devils':'duke-blue-devils', 'Kansas Jayhawks':'kansas-jayhawks'}


def at_label(value):
    at = timestamp(value)
    if not at:
        return 'Unknown time'
    return at.astimezone(ZoneInfo('America/New_York')).strftime('%b %d · %-I:%M %p ET')


def point(n):
    return f'{n:+g}' if n else '0'


def logo(team):
    mark = MARKS.get(team)
    return f'<img alt="" src="/team-marks/{mark}.png">' if mark else ''


def timeline(offer):
    values = offer['history']
    if len(values) < 2:
        return '<p>Only one distinct saved quote. No trend yet.</p>'
    times = [timestamp(row['at']).timestamp() for row in values]
    lines = [row['line'] for row in values]
    lo, hi = min(lines), max(lines)
    path = [(12 + 296 * (t-times[0])/(times[-1]-times[0]), 64-50*(l-lo)/(hi-lo) if hi!=lo else 39)
            for t,l in zip(times,lines)]
    points = ' '.join(f'{x:.1f},{y:.1f}' for x,y in path)
    return (f'<p><strong>{point(lines[0])} → {point(lines[-1])}</strong> · {escape(offer["book"])} · {escape(offer["selection"])}</p>'
            f'<svg viewBox="0 0 320 78" role="img" aria-label="Saved spread from {point(lines[0])} to {point(lines[-1])}">'
            f'<polyline points="{points}" fill="none" stroke="#d8f1aa" stroke-width="2"/></svg>'
            f'<div class="times"><span>{at_label(values[0]["at"])}</span><span>{at_label(values[-1]["at"])}</span></div>'
            '<p>First observed is not necessarily the opener. A flat line doesn’t rule out price changes.</p>')


def card(game, rows, result, move):
    q = rows[0]
    away, home = escape(q['away']), escape(q['home'])
    offers = result['offers']
    preferred = next((o for o in offers if move and o['selection']==move['selection'] and o['bookKey']==move['bookKey']),None)
    if preferred is None:
        preferred = max(offers,key=lambda o:len(o['history']),default=None)
    if move:
        if move['kind']=='price':
            text=f"{move['selection']} {point(move['toLine'])}: {move['fromOdds']:+} → {move['toOdds']:+}"
        else:
            text=f"{move['selection']} {point(move['fromLine'])} → {point(move['toLine'])}"
        headline=f'<strong>{escape(text)}</strong><small>{escape(BOOKS.get(move["bookKey"],move["bookKey"]))} · saved observation</small>'
    else:
        headline=f'<small>{at_label(q["kickoff"])}</small>'
    prices=''.join(f'<li>{escape(o["selection"])} {point(o["line"])} ({o["odds"]:+}) · {escape(o["book"])}</li>' for o in offers)
    contexts=[]
    for note in result['contexts']:
        url=note['url']
        # External evidence links can only be sourced public HTTPS links.
        if re.match(r'^https://[A-Za-z0-9.-]+(?:/|$)',url):
            contexts.append(f'<li>{escape(note["detail"])} <a href="{escape(url,quote=True)}">Source</a></li>')
    details=(''.join(contexts) and '<ul>'+''.join(contexts)+'</ul>') or '<p>No game-specific lineup or weather context verified at capture.</p>'
    return (f'<details class="game" id="{game}"><summary><div>{logo(q["away"])}{away}</div><div>{logo(q["home"])}{home}</div>{headline}</summary>'
            '<div class="inside"><h3>Saved line history</h3>'
            +(timeline(preferred) if preferred else '<p>No same-book, same-side spread available.</p>')
            + '<h3>What Juju verified</h3>'+details
            + f'<details><summary>Prices at capture</summary><ul>{prices}</ul></details></div></details>')


def render(db, now):
    sections = []
    summary = {}
    for league, label in LEAGUES.items():
        scans = db.recent('odds',f'{league}:spreads',limit=64)
        scans = [s for s in scans if timestamp(s['ingestedAt'])<=now]
        if not scans:
            sections.append(f'<section id="{league}"><h2>{label}</h2><p>No saved scan yet.</p></section>')
            continue
        latest=scans[0]
        captured=timestamp(latest['ingestedAt'])
        # Validate at capture, not at page load: this is explicitly a recording.
        # Context loaded later than capture must not leak into the archived view.
        groups=defaultdict(list)
        for q in latest['data']['quotes']:
            if q['market']=='Spread' and q['bookKey'] in BOOKS and quote_status(q,captured)=='current' and re.fullmatch(r'[a-f0-9]{32}',q['eventId']):
                groups[q['eventId']].append(q)
        moves={}
        for r in public_findings(db,latest,captured):
            for m in r['moves']:
                if any(q['selection']==m['selection'] and q['bookKey']==m['bookKey'] and q['line']==m['toLine'] and
                       q['odds']==m['toOdds'] and q['providerUpdatedAt']==m['toUpdatedAt'] for q in groups.get(r['eventId'],[])):
                    moves[r['eventId']]=m
                    break
        ordered=sorted(groups,key=lambda game:groups[game][0]['kickoff'])
        highlights=sorted(moves,key=lambda g:(not moves[g]['keyNumber'],moves[g]['kind']=='price',groups[g][0]['kickoff']))[:3]
        rest=[g for g in ordered if g not in highlights]
        nba=db.latest('nba-official','injuries') if league=='nba' else None
        inspected=set()
        history_count=0
        notes_count=0
        def one(g):
            nonlocal history_count, notes_count
            entries=[]
            bracket=db.latest('verified-context',f'{league}:{g}')
            q=groups[g][0]
            if bracket and timestamp(bracket['ingestedAt'])<=captured and bracket['data'].get('kickoff')==q['kickoff'] and bracket['data'].get('teams')==[q['away'],q['home']]:
                entries.extend(bracket['data']['entries'])
            if nba and timestamp(nba['ingestedAt'])<=captured:
                entries.extend(nba_injuries_for_game(nba['data'],q,captured))
            if g in moves:
                saved=next((row.get('injuries') for row in (db.briefing(latest['snapshotId']) or []) if row['eventId']==g),None)
                if saved and timestamp(saved['checkedAt'])<=captured:
                    checked=timestamp(saved['checkedAt'])
                    entries.extend({'kind':'availability','title':'Official NFL injury report',
                        'detail':f'{entry["player"]} · {entry["status"]}',
                        'url':'https://www.nfl.com/injuries/','observedAt':saved['checkedAt'],
                        'validThrough':min(timestamp(q['kickoff']),checked+timedelta(minutes=15)).isoformat()} for entry in saved['entries'])
            result=analysis(scans,g,captured,entries)
            if g not in inspected:
                history_count+=any(len(o['history'])>1 for o in result['offers'])
                notes_count+=bool(result['contexts'])
                inspected.add(g)
            return card(g,groups[g],result,moves.get(g))
        first=''.join(one(g) for g in highlights)
        others=''.join(one(g) for g in rest)
        verdict='Moves to review' if highlights else ('No material move verified' if groups else 'No verified prices at capture')
        sections.append(f'<section id="{league}"><small>{label} · {at_label(latest["ingestedAt"])}</small><h2>{verdict}</h2>{first}'
            +(f'<details class="more"><summary>{"More games" if first else "All games"} · {len(rest)}</summary>{others}</details>' if rest else '')+'</section>')
        summary[league]={'games':len(ordered),'withHistory':history_count,'withContext':notes_count,'changed':len(moves),'capturedAt':latest['ingestedAt']}
    return shell(''.join(sections)),summary


def shell(content):
    return '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Juju · Saved spreads</title>
<style>
@font-face{font-family:DM;src:url('/fonts/dm-sans-latin.woff2') format('woff2');font-weight:100 900;font-display:swap}
*{box-sizing:border-box}html{color-scheme:dark;scroll-behavior:smooth}body{margin:0;background:#111210;color:#f5f5f0;font:15px/1.5 DM,system-ui,sans-serif}
main{max-width:480px;margin:auto;padding:18px min(5vw,28px) 38px}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:26px}
header strong{font-size:24px;font-weight:550;letter-spacing:-.08em}h1{font-size:36px;line-height:1.1;margin:4px 0 7px;letter-spacing:-.05em;font-weight:520}
p{margin:5px 0 13px;color:#b3b6ab}small{font-size:12px;color:#b3b6ab;display:block}h2{font-size:26px;letter-spacing:-.04em;font-weight:520;margin:3px 0 13px}
h3{font-weight:550;font-size:15px;margin:12px 0 4px}nav{display:flex;border-bottom:1px solid #353830;gap:14px;margin:9px 0 23px}
nav a{padding:11px 4px;min-height:44px;text-decoration:none}a{color:#d8f1aa;text-underline-offset:3px}
section{margin-bottom:31px;scroll-margin-top:12px}.game,.more{border-top:1px solid #353830}.game summary,.more>summary{padding:13px 5px;cursor:pointer;min-height:44px}
summary>div{display:flex;align-items:center;gap:7px;font-size:14px}summary strong{display:block;margin-top:6px;font-size:17px;font-weight:540}
summary img{width:20px;height:20px;object-fit:contain;border-radius:4px;background:#ecefe8}.inside{padding:3px 6px 12px}.times{display:flex;justify-content:space-between;color:#b3b6ab;font-size:12px}
svg{display:block;width:100%;background:#191a18;border-radius:8px}ul{padding-left:19px}li{margin:5px 0}small.note{padding-top:10px}
</style><main><header><strong>juju.</strong><a href="/">Sample replay</a></header>
<small>REAL DATA · SAVED SCANS</small><h1>Today</h1><p>Real pregame spreads from The Odds API. Tap a game to see the line history. Prices are saved observations, not live quotes or picks.</p>
<nav aria-label="Jump to a league"><a href="#nfl">NFL</a><a href="#nba">NBA</a><a href="#ncaab">Men’s college</a></nav>'''+content+'''<small class="note">Research only. Refreshing this page never requests odds from the provider.</small></main></html>'''


def main():
    import json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    html, summary=render(Store(os.environ['RESEARCH_DB_PATH']),utcnow().astimezone(timezone.utc))
    if set(summary)!=set(LEAGUES):
        raise SystemExit('Not all three leagues have saved scans; kept the existing page.')
    args.out.write_text(html,encoding='utf-8')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
