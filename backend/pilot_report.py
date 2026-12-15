"""Render a compact private record of a completed pilot; no external requests."""
import argparse
import json
import sqlite3
from contextlib import closing
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from .providers import timestamp
from .research_cut import reconstruct, snapshot_at

BOOKS = {'draftkings':'DraftKings','fanduel':'FanDuel','betmgm':'BetMGM'}
LEAGUES = {'nfl':'NFL','nba':'NBA','ncaab':'Men’s college basketball'}
ET = ZoneInfo('America/New_York')


def shown_at(at):
    return at.astimezone(ET).strftime('%b %d, %Y · %I:%M %p ET')


def signed(n):
    return f'{n:+g}'.replace('-', '−')


def render(db, report):
    rows = []
    for league, title in LEAGUES.items():
        scan = report['leagueChecks'].get(league, {})
        at = timestamp(scan.get('capturedAt'))
        snapshot = snapshot_at(db, 'odds', f'{league}:spreads', at) if at else None
        if not snapshot or snapshot['at'] != at:
            rows.append(f'<section><h2>{title}</h2><p>No recorded scan for this league.</p></section>')
            continue
        ids = {q['eventId'] for q in snapshot['data']['quotes']}
        checks = [reconstruct(db,event,at,league) for event in ids]
        eligible = [c for c in checks if c['quotes']]
        eligible.sort(key=lambda c:(c['status']!='usable',c['kickoff'],c['eventId']))
        possible = sum(c['status']=='usable' for c in eligible)
        piece = f'<section><h2>{title}</h2><p class="meta">{shown_at(at)}</p><p><strong>{len(eligible)}</strong> games had a fresh spread · <strong>{possible}</strong> had an exact-line market benchmark</p>'
        if eligible:
            example = eligible[0]
            away,home = example['teams']
            quotes = [q for q in example['quotes'] if q['selection']==away and q['bookKey'] in BOOKS]
            piece += f'<article><h3>{escape(away)} at {escape(home)}</h3><p class="meta">Recorded example · away spread</p>'
            for q in sorted(quotes,key=lambda r:r['bookKey']):
                piece += f'<div class="quote"><span>{BOOKS[q["bookKey"]]}</span><span>{signed(q["line"])} &nbsp; {signed(q["odds"])}</span></div>'
            piece += '</article>'
        rows.append(piece+'</section>')
    injuries = report.get('nbaInjuryReport', {})
    if at := timestamp(injuries.get('publishedAt')):
        rows.append(f'<section><h2>NBA availability</h2><p>Official injury report dated {shown_at(at)} was retrieved. Only matched, listed players count as evidence.</p></section>')
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Juju · Recorded data check</title>
<style>
@font-face{font-family:"DM Sans";src:url("/fonts/dm-sans-latin.woff2") format("woff2");font-weight:100 1000;font-display:swap}
*{box-sizing:border-box}body{margin:0;background:#111210;color:#f5f5f0;font:400 15px/1.5 "DM Sans",system-ui,sans-serif}
main{max-width:510px;margin:auto;padding:24px 18px 48px}a{color:#d8f1aa}h1{font:500 34px/1.1 "DM Sans",system-ui;margin:18px 0 8px;letter-spacing:-1px}
h2{font-size:20px;font-weight:600;margin:0}h3{font-size:15px;font-weight:600;margin:0}p{margin:.4em 0}.meta{font-size:13px;color:#b3b6ab}
section{margin-top:14px;padding:15px;border-radius:14px;background:#191a18}article{margin-top:12px;padding-top:11px;border-top:1px solid #353830}
.quote{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid #353830;font-variant-numeric:tabular-nums}
</style></head><body><main><a href="/">← Back to sample demo</a><h1>Recorded data check</h1>
<p><b>Real sportsbook data captured once. Not live odds and not a pick.</b></p>
<p class="meta">A benchmark needs two other books reporting both sides at the same half-point line. That benchmark is a market reference, not a forecast.</p>
""" + ''.join(rows) + '<p class="meta">Source: The Odds API. Research only.</p></main></body></html>'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('db','report','output'):
        parser.add_argument('--'+arg,required=True,type=Path)
    args=parser.parse_args()
    with closing(sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        page=render(db,json.loads(args.report.read_text(encoding='utf-8')))
    args.output.write_text(page,encoding='utf-8')


if __name__=='__main__':
    main()
