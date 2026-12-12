"""Opt-in single-game proof: parse registered official pregame notes, not an LLM."""
from datetime import timedelta
import re
import shutil
import subprocess

from .providers import request, timestamp

# An explicitly matched source, not automated discovery or league-wide coverage.
NOTES='https://goheels.com/documents/download/2026/12/11/10opp-atGeorgetown.pdf'
TIP='2026-12-12T17:00:00Z'
AWAY='North Carolina Tar Heels'
HOME='Georgetown Hoyas'


def parse_first_page(layout):
    normalized=' '.join(layout.upper().split())
    if ('DECEMBER 12, 2026 (NOON ET)' not in normalized or
        'CAPITAL ONE ARENA (WASHINGTON, D.C.)' not in normalized or
        not re.search(r'GEORGETOWN\s*\(8-2\)\s+(?:VS\.?\s+)?NORTH CAROLINA\s*\(6-3\)',normalized)):
        raise ValueError('Official note identity was not verified.')
    metrics={}
    for label, pattern in [('fg','FG%'),('defense',r'OPP\s+FG%'),('threes',r'3PT%')]:
        values=re.findall(r'(\d{2}\.\d)\s+'+pattern+r'\s+(\d{2}\.\d)(?:\s|$)',layout)
        if len(values)!=1 or any(not 0<float(n)<100 for n in values[0]):
            raise ValueError('Official note numbers could not be verified.')
        metrics[label]=values[0]
    return metrics


def official_brief(report, now, transport=request):
    """Attach only to the intended pretip card. Leave frozen results untouched."""
    tip=timestamp(TIP)
    if now>=tip:
        return False
    row=next((r for r in report['leagues']['ncaab']['decisions'] if
              (r['away'],r['home'])==(AWAY,HOME) and timestamp(r.get('kickoff')) and
              abs(timestamp(r['kickoff'])-tip)<=timedelta(minutes=2)),None)
    if not row:
        return False
    raw,_=transport(NOTES)
    converter=shutil.which('pdftotext')
    if not converter or not raw.startswith(b'%PDF-') or len(raw)>12_000_000:
        raise ValueError('Official PDF was not readable.')
    try:
        page=subprocess.run([converter,'-f','1','-l','1','-layout','-','-'],input=raw,
                            capture_output=True,check=True,timeout=8).stdout.decode('utf-8')
    except (subprocess.SubprocessError,UnicodeError):
        raise ValueError('Official PDF was not readable.') from None
    m=parse_first_page(page)
    gf,uf=m['fg']; gd,ud=m['defense']; gt,ut=m['threes']
    source=NOTES+'#page=1'
    row['researchCutoff']=tip.isoformat()
    row['collegeNote']=[
        {'title':'Georgetown’s case: make shots at home',
         'text':f"The Hoyas entered shooting {gf}% overall and {gt}% from three, compared with UNC’s {uf}% and {ut}%. If Georgetown can keep generating clean looks, that’s the offensive case for the Hoyas.",
         'sources':[source]},
        {'title':'UNC’s countercase: take away those looks',
         'text':f"UNC had held opponents to {ud}% shooting, compared with {gd}% for Georgetown. The matchup question is whether UNC can keep Georgetown below its usual shooting level. These are season-to-date rates, not adjusted for schedule strength or shot quality, and they don’t tell us which side covers the saved line.",
         'sources':[source]}
    ]
    return True
