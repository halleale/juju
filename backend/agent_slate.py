"""Private Juju research home, rendered from an agent run without additional provider calls."""
from argparse import ArgumentParser
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .agent_schedule import attach_saved_schedule
from .agent_writeup import BOOK_NAMES, narrative
from .college_matchup_notes import official_brief
from .providers import ProviderError, timestamp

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
[hidden]{display:none!important}.schedule{margin:.55rem 0 1rem;background:#172019;border:1px solid var(--line);border-radius:.7rem;padding:.72rem .8rem}.schedule summary{cursor:pointer;font-weight:600}.schedule h3{margin-top:.7rem}.schedule-game{display:flex;justify-content:space-between;gap:.45rem;padding:.44rem 0;border-bottom:1px solid var(--line);font-size:.9rem}.schedule-game time{color:var(--dim);white-space:nowrap;font-size:.82rem}.take{color:#dce3db;margin:.6rem 0}.watch{color:#ebd8a9}.college-filter{display:block;margin:.6rem 0;width:100%;border:1px solid var(--line);border-radius:.5rem;background:#181f1a;color:var(--ink);padding:.65rem .75rem;font:inherit}
.college-review{margin:.75rem 0 1.16rem}.college-review .stamp{margin-bottom:.5rem}
footer{border-top:1px solid var(--line);margin-top:1.65rem;padding-top:.7rem;font-size:.875rem;color:var(--dim)}.verdict{color:#ebd8a9}.end{margin-top:.9rem}
"""
JS="""<script>
const etDate=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'});
const dateKey=d=>{const parts=Object.fromEntries(etDate.formatToParts(d).map(p=>[p.type,p.value]));return parts.year+'-'+parts.month+'-'+parts.day;};
const nav=[...document.querySelectorAll('.filter')], view=[...document.querySelectorAll('.panel')];
function choose(id){if(!view.some(p=>p.id===id))return;view.forEach(p=>p.hidden=p.id!==id);nav.forEach(a=>{if(a.hash==='#'+id)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current');});}
nav.forEach(a=>a.addEventListener('click',e=>{e.preventDefault();history.replaceState(null,'',a.hash);choose(a.hash.slice(1));}));
choose(view.some(p=>p.id===location.hash.slice(1))?location.hash.slice(1):'ncaab');
function age(){
 const cards=[...document.querySelectorAll('[data-college-tip]')], date=dateKey(new Date());
 for(const item of cards){const tip=new Date(item.dataset.collegeTip), today=tip.getTime()>Date.now()&&dateKey(tip)===date;
  const dest=document.getElementById(today?'today-college':'other-college');
  if(item.parentElement!==dest)dest.append(item);
 }
 collegeFilter();
 document.querySelectorAll('[data-tip]').forEach(x=>{let t=Date.parse(x.dataset.tip);if(Number.isFinite(t)&&Date.now()>=t)x.textContent='Pregame archive · no final in this report';});
 document.querySelectorAll('[data-game-start]').forEach(x=>{x.hidden=Date.now()>=Date.parse(x.dataset.gameStart);});
 document.querySelectorAll('.schedule-day').forEach(x=>{x.hidden=!x.querySelector('.schedule-game:not([hidden])');});
 document.querySelectorAll('.schedule').forEach(x=>{let n=x.querySelectorAll('.schedule-game:not([hidden])').length;
 x.querySelector('.upcoming-total').textContent=n?' · '+n:''; x.querySelector('.none-upcoming').hidden=n>0;});
}
function collegeFilter(){
 const field=document.getElementById('college-search'),today=document.getElementById('today-college');
 const q=field?.value.trim().toLowerCase()||'';
 if(!today)return;
 const only=document.getElementById('college-evidence-toggle')?.checked;
 for(const item of today.children)item.hidden=!item.dataset.teams.toLowerCase().includes(q)||(only&&item.dataset.coverage!=='sourced');
 const count=today.querySelectorAll(':scope > :not([hidden])').length;
 document.getElementById('college-count').textContent=count ? count+(count===1?' game with saved research':' games with saved research') :
 (q?'No matches. Try a team name or turn off the sourced filter.':only?'No remaining games today with sourced matchup context.':'No upcoming games today with saved research. Check the schedule below.');
}
document.getElementById('college-search')?.addEventListener('input',collegeFilter);
document.getElementById('college-evidence-toggle')?.addEventListener('change',collegeFilter);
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
           'www.nba.com':'Official NBA game page','official.nba.com':'Official NBA report','ak-static.cms.nba.com':'Official NBA report','api.weather.gov':'NWS forecast','goheels.com':'Official team game notes'}
    links=[]
    for u in dict.fromkeys(urls):
        p=urlsplit(u)
        if p.scheme=='https' and p.hostname:
            links.append(f'<a href="{esc(u)}">{esc(names.get(p.hostname,p.hostname))}</a>')
    return '<span class="sources">'+' '.join(links)+'</span>' if links else ''


def reasoning(row):
    return ''.join(f'<div class="brief"><h3>{esc('Why there’s no pick' if b["title"]=='Why Juju passed' else b["title"])}</h3><p>{esc(b["text"])}</p>{sources(b["sources"])}</div>'
                   for b in row.get('writeup') or narrative(row))


def display_player(value):
    last, separator, first=value.partition(',')
    return f'{first.strip()} {last.strip()}' if separator and first.strip() else value


def brief_summary(row):
    """Editorial display only; never convert evidence coverage into a pick."""
    evidence=row.get('evidence',[])
    flags=[e for e in evidence if e.get('player') and
           (e.get('status')=='Doubtful' or (row['league']=='nfl' and e.get('position')=='QB' and e.get('status')=='Questionable'))]
    if flags:
        e=flags[0]
        return 'Watch',f"Recheck {display_player(e['player'])}’s availability before the game. Listed as {e['status'].lower()} when checked; Juju hasn’t measured an impact on the spread."
    statuses=[e for e in evidence if e.get('player') and e.get('status') in ('Out','Questionable','Probable')]
    if statuses:
        e=statuses[0]
        return 'Research only',f"{display_player(e['player'])} was listed {e['status'].lower()}. The missing piece is how the expected lineup changes the matchup; no cover forecast yet."
    if row.get('moves'):
        return 'Research only','Juju found a change in the saved market. The move alone doesn’t tell us which team is undervalued.'
    return 'Research only','Juju has saved spreads, but not enough verified matchup evidence to make a case for either side.'


def schedule_view(rows, open_by_default=False):
    sections=defaultdict(list)
    for row in rows:
        tip=timestamp(row.get('kickoff'))
        if tip:
            sections[tip.astimezone(ET).date()].append((tip,row))
    opened=' open' if open_by_default else ''
    out=[f'<details class="schedule"{opened}><summary>Upcoming games<span class="upcoming-total"> · {len(rows)}</span></summary>',
         '<p class="muted">Next 7 days in the saved feed. Schedule only; times can change.</p>']
    if rows:
        out.append(f'<p class="stamp">Schedule saved {time(rows[0].get("savedAt"))}</p>')
    out.append(f'<p class="muted none-upcoming"{" hidden" if rows else ""}>No upcoming games in this saved feed.</p>')
    for day,pairs in sorted(sections.items()):
        out.append(f'<div class="schedule-day"><h3>{esc(day.strftime("%A, %b %-d"))}</h3>')
        for tip,row in sorted(pairs,key=lambda v:(v[0],v[1]['home'],v[1]['away'])):
            out.append(f'<div class="schedule-game" data-game-start="{esc(row["kickoff"])}">'
                       f'<span>{esc(row["away"])} at {esc(row["home"])}</span>'
                       f'<time datetime="{esc(row["kickoff"])}">{esc(tip.astimezone(ET).strftime("%-I:%M %p ET"))}</time></div>')
        out.append('</div>')
    return ''.join(out)+'</details>'


def matchup(row, college=False):
    stamp=f'<span data-tip="{esc(row.get("researchCutoff") or row["kickoff"])}">Saved pregame research</span>'
    name=f'{row["away"]} at {row["home"]}'
    label, takeaway=brief_summary(row)
    coverage='sourced' if row.get('collegeNote') else 'market'
    if college and coverage=='market':
        label='Spreads only'
    elif college:
        label='Matchup context'
        takeaway='Here’s what the published team numbers suggest for each side, and what they can’t tell us about the spread.'
    college_attrs=(f' data-college-tip="{esc(row.get("researchCutoff") or row["kickoff"])}" data-teams="{esc(name)}" data-coverage="{coverage}"' if college else '')
    out=[f'<details class="match"{college_attrs}><summary><span class="name">{esc(name)}</span><span class="sub muted">{esc(label)} · {stamp}</span></summary>',
         f'<div class="match-body"><p class="take">{esc(takeaway)}</p>']
    match_time=time(row.get('officialTip') or row['kickoff'])
    out.append(f'<p class="stamp">Scheduled start {match_time}<br>Quotes saved {time(row["savedAt"])}</p>')
    if row.get('collegeNote'):
        by_book=defaultdict(dict)
        for offer in row['offers']:
            by_book[offer['bookKey']][offer['selection']]=offer
        paired=next(((book,offers) for book,offers in by_book.items() if
                     row['home'] in offers and row['away'] in offers),None)
        if paired:
            book,quotes=paired
            legs=' / '.join(f"{team} {quotes[team]['line']:+g} ({quotes[team]['odds']:+d})"
                             for team in (row['away'],row['home']))
            out.append(f'<p class="stamp">Saved reference at {esc(BOOK_NAMES.get(book,book))}: {esc(legs)}. Not a current offer.</p>')
        out.append(reasoning({**row,'writeup':row['collegeNote']}))
        if row.get('collegeDiscovery'):
            out.append(f'<p class="stamp">Source checked {time(row.get("collegeSourceCheckedAt"))} · {sources([row["collegeDiscovery"]])}</p>')
        out.append('<p class="stamp">Generated from official team notes. No pick issued.</p>')
    blocks=row.get('writeup') or narrative(row)
    if row.get('collegeNote'):
        blocks=[b for b in blocks if b['title']!='What’s missing']
        blocks.append({'title':'What we haven’t verified',
                       'text':'Player availability and opponent-adjusted team strength. The team notes are context, not a cover forecast.',
                       'sources':[]})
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
        bits.append('<details><summary>Saved pregame reasoning</summary><p class="stamp">No pick issued · frozen before the game</p>'
                    +(reasoning({**row['decision'],'writeup':row['decision']['collegeNote']})
                      if row['decision'].get('collegeNote') else '')
                    +reasoning(row['decision'])+'</details>')
    return ''.join(bits)+f'<p class="stamp">Quotes saved {time(offer["capturedAt"])} · {sources([offer["resultSourceUrl"]])}</p></div></details>'


def render(report, now=None):
    if report.get('recommendationsEnabled') is not False:
        raise ValueError('This research-only view cannot publish active picks.')
    now=now or datetime.now(timezone.utc)
    total=sum(len(x['decisions']) for x in report['leagues'].values())
    grades=sum(len(x.get('recentGrades',x['settlements'])) for x in report['leagues'].values())
    grade_text=(f' · {grades} graded saved research '+('record' if grades==1 else 'records')) if grades else ' · No finals graded in this report'
    is_live=report.get('mode')=='live'
    mode='Scheduled research run' if is_live else 'Replay of real saved data'
    out=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Juju · Research</title><style>{CSS}</style><main>',
         '<header><div class="brand">juju.</div><a class="demo" href="/demo.html">Sample demo</a></header>',
         '<div class="hero"><p class="kicker">PRIVATE RESEARCH BETA</p><h1>Saved research</h1>'
         '<p class="state">Browse the upcoming slate and see what Juju could verify. No picks are issued in this beta.</p>'
         f'<p class="stamp">{mode} · {time(report["startedAt"])}<br>{total} matchup briefs{grade_text}. Saved, not live.</p></div>']
    out.append('<nav aria-label="League">'+''.join(f'<a class="filter" href="#{k}">{title}</a>' for k,title in SPORTS.items())+'</nav>')
    for league,title in SPORTS.items():
        group=report['leagues'][league]
        out.append(f'<section class="panel" id="{league}"><h2>{title}</h2>')
        if league=='ncaab':
            out.append('<div class="college-review"><h3>Today’s college slate</h3>'
                       '<p class="stamp">Pregame only · Eastern time · saved spreads, not live offers</p>'
                       '<label for="college-search">Find a team</label><input type="search" class="college-filter" id="college-search" placeholder="e.g. North Carolina">'
                       '<label><input id="college-evidence-toggle" type="checkbox"> Only show games with matchup context</label>'
                       '<p class="muted" id="college-count" aria-live="polite"></p><div id="today-college">')
            today=[]
            other=[]
            for row in sorted(group['decisions'],key=lambda r:(not bool(r.get('collegeNote')),r['kickoff'])):
                tip=timestamp(row.get('researchCutoff') or row['kickoff'])
                bucket=today if tip and tip>now and tip.astimezone(ET).date()==now.astimezone(ET).date() else other
                bucket.append(matchup(row,college=True))
            out.extend(today)
            out.append('</div><details class="end"><summary>Other dates and pregame archive</summary><div id="other-college">')
            out.extend(other)
            out.append('</div></details></div>')
        out.append(schedule_view(group.get('upcoming',[]),open_by_default=not group['decisions']))
        for warning in group.get('warnings',[]):
            out.append(f'<p class="muted">{esc(warning)}</p>')
        if league!='ncaab':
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
    p.add_argument('--saved-schedule-db',type=Path,help='Attach schedule to an archived pilot report from its read-only ledger.')
    p.add_argument('--registered-college-notes',action='store_true',help='Discover one supported official pregame notes PDF; no odds calls.')
    a=p.parse_args()
    report=json.loads(a.report.read_text(encoding='utf-8'))
    if a.saved_schedule_db:
        attach_saved_schedule(report,a.saved_schedule_db)
    if a.registered_college_notes:
        try:
            found=official_brief(report,datetime.now(timezone.utc))
            if not found:
                p.exit(3,'No verified pregame note matched this report.\n')
        except (ProviderError,ValueError) as exc:
            p.exit(3,f'{exc}\n')
    a.output.write_text(render(report),encoding='utf-8')


if __name__=='__main__':
    main()
