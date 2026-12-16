"""Render the owner QA experience from synthetic fixtures and saved audit totals."""
import argparse
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
import sqlite3

from .spread_shadow_mvp import audit, evaluate

LEAGUE_LABELS={'nfl':'NFL','nba':'NBA','ncaab':'Men’s college basketball'}


def cases():
    tip=datetime(2026,1,1,20,tzinfo=timezone.utc)
    captured=(tip-timedelta(minutes=70)).isoformat()
    for league,price,away_price,p in (
        ('nfl',-110,-110,(.55,.04,.41)),
        ('nba',-140,130,(.49,.04,.47)),
        ('ncaab',-110,-110,(.51,0.,.49)),
    ):
        line=-3.5 if league=='ncaab' else -3
        base={'eventId':league+'-example','home':'Sample Home','away':'Sample Away',
              'league':league,'bookKey':'Sample book','kickoff':tip.isoformat(),'capturedAt':captured,
              'providerUpdatedAt':(tip-timedelta(minutes=71)).isoformat()}
        q={**base,'line':line,'odds':price,'selection':base['home']}
        a={**base,'line':-line,'odds':away_price,'selection':base['away']}
        row={'eventId':base['eventId'],'kickoff':base['kickoff'],'frozenAt':captured,
             'quote':q,'oppositeQuote':a,'model':dict(zip(('cover','push','loss'),p)),
             'modelContext':{'league':league,'eventId':base['eventId'],'homeLine':line,
                             'cutoff':(tip-timedelta(minutes=60)).isoformat(),'modelVersion':'synthetic-qa'}}
        yield league,'Original forecast and quote',evaluate(league,row)
        if league=='nfl':
            yield league,'Both spread prices moved to a different line',evaluate(league,{
                **row,'quote':{**q,'line':-3.5},'oppositeQuote':{**a,'line':3.5}})


def render(stats):
    out=['''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>Juju · Picks QA</title>
<style>
*{box-sizing:border-box}body{background:#10161b;color:#f5f8fa;margin:0;font:16px/1.5 system-ui,sans-serif}
main{max-width:570px;margin:auto;padding:22px 18px}a{color:#8ce1dc}nav{display:flex;gap:15px;flex-wrap:wrap}
nav a{display:inline-flex;min-height:44px;align-items:center}h1,h2,h3,p{margin:0 0 9px}h1{line-height:1.12}
.eyebrow,small{color:#b7c7cf}.card{background:#19242d;border:1px solid #30434c;padding:14px;border-radius:12px;margin:10px 0}
strong{color:#a0ebe0}section{margin:20px 0}.coverage{border-top:1px solid #41515b;padding-top:14px}
</style></head><body><main><a href="/agent-report.html#nfl">Back to research preview</a>
<p class="eyebrow">PRIVATE QA · SAMPLE DATA · NOT LIVE</p><h1>Test Juju’s spread decisions</h1>
<p>These fictional matchups test the decision logic. No live lines or betting recommendations.</p>
<nav aria-label="Leagues"><a href="#nfl">NFL</a><a href="#nba">NBA</a><a href="#ncaab">Men’s college</a></nav>''']
    titles={'test_lean':'Test lean','test_pass':'Pass in test','not_evaluated':'Not evaluated'}
    explanations={'cleared_test_price_guard':'The evaluated price clears the test threshold.',
                  'price_did_not_clear_test_guard':'No price cleared the test threshold.',
                  'forecast_spread_not_verified':'The spread changed. The old forecast is not reused.'}
    rows=list(cases())
    for league,label in LEAGUE_LABELS.items():
        out.append(f'<section id="{league}"><h2>{label}</h2>')
        for side,scenario,result in rows:
            if side!=league:
                continue
            out.append(f'<article class="card"><h3>{escape(scenario)}</h3><p><strong>{titles[result["status"]]}</strong></p>')
            out.append(f'<p>{escape(explanations.get(result["reason"],"No qualifying forecast."))}</p>')
            for key,label_text in (('likelyCoverSide','More likely side'),('evaluatedOffer','Best-priced side evaluated')):
                if offer:=result.get(key):
                    out.append(f'<p>{label_text}: <b>{escape(offer["selection"])} {offer["line"]:+g}</b> ({offer["odds"]:+d})'
                               f' · {offer["modelCover"]:.0%} sample cover chance</p>')
            if 'modelPush' in result:
                out.append(f'<small>{result["modelPush"]:.0%} sample push chance</small>')
            out.append('</article>')
        out.append('</section>')
    out.append('<section class="coverage"><h2>Saved-data coverage</h2>')
    out.append(f'<p>NFL: {stats["nfl"]["frozen"]} archived on-time forecasts. These predate the new exact-spread receipt; the safety check does not promote them to new picks.</p>')
    for league in ('nba','ncaab'):
        m=stats[league]
        out.append(f'<p>{LEAGUE_LABELS[league]}: {m["qualifyingEvents"]} of {m["observedEvents"]} saved games had qualifying lines. This is a quote audit, not a model performance result.</p>')
    return ''.join(out)+'</section></main></body></html>'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
        output=render(audit(db))
    args.out.write_text(output,encoding='utf-8')


if __name__=='__main__':
    main()
