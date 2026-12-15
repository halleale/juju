"""Build an owner-only NFL test-status overlay from a local, read-only ledger."""
import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
import sqlite3
import tempfile

from .nfl_group_validation import score_status
from .nfl_matchup_stats import ET, TEAMS, kickoff, read_rows

ANCHOR='<section class="panel" id="nfl"><h2>NFL</h2>'
MARK='id="nfl-test-status"'
NAMES={v:k for k,v in TEAMS.items()}
LABELS={'forecast_saved':'Forecast saved','not_run':'Not run','skipped':'Skipped'}
REASONS={
    'awaiting_window':'No pregame forecast saved yet.',
    'window_closed':'No run before the pregame cutoff.',
    'attempt_in_progress':'A test was attempted; no result recorded yet.',
    'attempt_without_receipt':'A test was attempted but left no result.',
    'no_matching_forecast':'No matching forecast in the saved test.',
    'capture_window_missed':'The pregame cutoff was missed.',
    'market_snapshot_outside_window':'The odds snapshot arrived outside the test window.',
    'matchup_evidence_missing':'Required matchup evidence wasn’t available.',
    'matchup_evidence_ambiguous':'Matchup evidence could not be matched safely.',
    'market_request_failed':'The odds request had no verified result.',
    'insufficient_fresh_quotes':'Not enough fresh, matching quotes.',
}


def render_status(db, schedule, start, end, now):
    if not timedelta(0)<=end-start<=timedelta(days=7):
        raise ValueError('Select at most eight calendar dates')
    tips=set()
    for fixture in schedule:
        if fixture.get('game_type')=='REG' and (tip:=kickoff(fixture)):
            if start<=tip.astimezone(ET).date()<=end:
                tips.add(tip.astimezone(timezone.utc))
    upcoming,earlier=[],[]
    for tip in sorted(tips):
        when=tip.astimezone(ET).strftime('%a %b %d · %I:%M %p ET')
        for game in score_status(db,tip,schedule,now):
            name=f'{NAMES.get(game["away"],game["away"])} at {NAMES.get(game["home"],game["home"])}'
            label=LABELS[game['state']]
            reason=REASONS.get(game['reason'],'') if game['reason'] else 'Saved before the test cutoff. Not a pick.'
            row=f'<li><strong>{escape(name)}</strong><br><small>{escape(when)}</small> · <strong>{label}</strong>'
            row+=f'<br><small>{escape(reason)}</small></li>' if reason else '</li>'
            (upcoming if tip>now else earlier).append(row)
    checked=now.astimezone(ET).strftime('%b %d · %I:%M %p ET')
    out=[f'<aside class="verdict-panel" {MARK}><h3>NFL forecast test status</h3>',
         f'<p class="stamp">Saved status · checked {escape(checked)} · no live picks</p>']
    if upcoming:
        out.append('<ul>'+''.join(upcoming)+'</ul>')
    elif not earlier:
        out.append('<p>No NFL fixtures in the selected schedule dates.</p>')
    if earlier:
        out.append(f'<details{" open" if not upcoming else ""}><summary>Earlier games · {len(earlier)}</summary><ul>'
                   +''.join(earlier)+'</ul></details>')
    return ''.join(out)+'</aside>'


def overlay(page, panel):
    if ('PRIVATE RESEARCH BETA' not in page or 'noindex,nofollow' not in page
        or page.count(ANCHOR)!=1 or MARK in page):
        raise ValueError('Expected the unmodified owner-only research preview artifact')
    return page.replace(ANCHOR,ANCHOR+panel,1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,required=True)
    p.add_argument('--schedule',type=Path,required=True)
    p.add_argument('--base',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--start',type=date.fromisoformat,required=True)
    p.add_argument('--end',type=date.fromisoformat,required=True)
    p.add_argument('--owner-only',action='store_true',required=True)
    a=p.parse_args()
    if a.base.resolve()==a.out.resolve():
        p.error('write a separate staged artifact, not the saved base')
    now=datetime.now(timezone.utc)
    with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        status=render_status(db,read_rows(a.schedule),a.start,a.end,now)
    staged=overlay(a.base.read_text(encoding='utf-8'),status)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=a.out.parent,delete=False) as f:
        f.write(staged)
    Path(f.name).replace(a.out)


if __name__=='__main__':
    main()
