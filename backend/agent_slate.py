"""Private Juju research home, rendered from an agent run without additional provider calls."""
from argparse import ArgumentParser
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from math import floor, isfinite
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .agent_schedule import attach_saved_schedule
from .agent_writeup import BOOK_NAMES, narrative
from .college_matchup_notes import official_brief
from .providers import ProviderError, timestamp
from .nfl_matchup_stats import MatchupStats, read_rows
from .nfl_lineup_updates import current_evidence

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
.match summary .name{font-weight:620}.match summary .sub{display:block;padding-left:.9rem;margin-top:.22rem}.match summary .card-why{display:block;padding-left:.9rem;margin-top:.37rem;color:#e1e9df;font-size:.91rem;line-height:1.38}.card-why strong{color:var(--accent);font-weight:600}.match-body{padding:.35rem .8rem .9rem;border-top:1px solid var(--line)}.brief{margin:.7rem 0}.brief p{margin-top:.23rem;font-size:.94rem;color:#dce3db}.sources{font-size:.875rem;display:inline-flex;flex-wrap:wrap;gap:.5em}
table{border-collapse:collapse;width:100%;margin:.5rem 0;table-layout:fixed;text-align:left}th,td{padding:.42rem .2rem;border-bottom:1px solid var(--line);font-size:.88rem;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
[hidden]{display:none!important}.schedule{margin:.55rem 0 1rem;background:#172019;border:1px solid var(--line);border-radius:.7rem;padding:.72rem .8rem}.schedule summary{cursor:pointer;font-weight:600}.schedule h3{margin-top:.7rem}.schedule-game{display:flex;justify-content:space-between;gap:.45rem;padding:.44rem 0;border-bottom:1px solid var(--line);font-size:.9rem}.schedule-game time{color:var(--dim);white-space:nowrap;font-size:.82rem}.take{color:#dce3db;margin:.6rem 0}.watch{color:#ebd8a9}.college-filter{display:block;margin:.6rem 0;width:100%;border:1px solid var(--line);border-radius:.5rem;background:#181f1a;color:var(--ink);padding:.65rem .75rem;font:inherit}
.college-review{margin:.75rem 0 1.16rem}.college-review .stamp{margin-bottom:.5rem}
.verdict-panel{margin:.55rem 0 .85rem;padding:.7rem .75rem;border-left:3px solid var(--accent);border-radius:.3rem;background:#202c22}.verdict-panel h3{margin:.08rem 0 .3rem}.quote-pair{display:grid;gap:.28rem;font-variant-numeric:tabular-nums}.quote-pair strong{font-weight:620}.college-part{margin:.7rem 0}.college-part p{margin-top:.24rem}.college-part>summary{cursor:pointer;font-weight:620}.line-history{margin:.6rem 0}.line-history figcaption{font-size:.875rem;color:var(--dim)}.line-history svg{width:100%;height:2.15rem;display:block;color:var(--accent)}.trend-labels{display:flex;justify-content:space-between;gap:.4rem;flex-wrap:wrap;font-variant-numeric:tabular-nums}
footer{border-top:1px solid var(--line);margin-top:1.65rem;padding-top:.7rem;font-size:.875rem;color:var(--dim)}.verdict{color:#ebd8a9}.end{margin-top:.9rem}
"""
JS="""<script>
const etDate=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'});
const dateKey=d=>{const parts=Object.fromEntries(etDate.formatToParts(d).map(p=>[p.type,p.value]));return parts.year+'-'+parts.month+'-'+parts.day;};
const nav=[...document.querySelectorAll('.filter')], view=[...document.querySelectorAll('.panel')];
function choose(id){if(!view.some(p=>p.id===id))return;view.forEach(p=>p.hidden=p.id!==id);nav.forEach(a=>{if(a.hash==='#'+id)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current');});}
nav.forEach(a=>a.addEventListener('click',e=>{e.preventDefault();history.replaceState(null,'',a.hash);choose(a.hash.slice(1));}));
choose(view.some(p=>p.id===location.hash.slice(1))?location.hash.slice(1):(document.querySelector('main').dataset.defaultLeague||'ncaab'));
function age(){
 const cards=[...document.querySelectorAll('[data-college-tip]')], date=dateKey(new Date());
 for(const item of cards){const tip=new Date(item.dataset.collegeTip), today=tip.getTime()>Date.now()&&dateKey(tip)===date;
  const dest=document.getElementById(today?'today-college':'other-college');
  if(item.parentElement!==dest)dest.append(item);
 }
 document.querySelectorAll('[data-brief-league]').forEach(item=>{
  const past=Date.now()>=Date.parse(item.querySelector('[data-tip]').dataset.tip);
  const dest=document.getElementById((past?'past-':'current-')+item.dataset.briefLeague);
  if(item.parentElement!==dest)dest.append(item);
 });
 document.querySelectorAll('[data-empty-briefs]').forEach(p=>p.hidden=!!document.getElementById('current-'+p.dataset.emptyBriefs).childElementCount);
 document.querySelectorAll('[data-archive-wrapper]').forEach(d=>d.hidden=!d.querySelector('.match'));
 document.querySelectorAll('[data-watch-tip]').forEach(link=>link.parentElement.hidden=Date.now()>=Date.parse(link.dataset.watchTip));
 document.querySelectorAll('[data-watch-queue]').forEach(box=>box.hidden=!box.querySelector('p:not([hidden]) [data-watch-tip]'));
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
document.querySelectorAll('[data-open-game]').forEach(link=>link.addEventListener('click',e=>{
 const card=document.getElementById(link.hash.slice(1));
 if(!card)return;
 e.preventDefault();const archive=card.closest('[data-archive-wrapper]');if(archive)archive.open=true;card.open=true;card.querySelector('summary')?.focus();card.scrollIntoView({block:'start'});
}));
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
           'www.nba.com':'Official NBA game page','official.nba.com':'Official NBA report','ak-static.cms.nba.com':'Official NBA report','api.weather.gov':'NWS forecast','goheels.com':'Official team game notes','github.com':'nflverse data','ukathletics.com':'UK Athletics game notes','storage.googleapis.com':'Official team game notes PDF'}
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



def college_reference(row):
    """Use a complete two-way quote from one book, not a synthetic best line."""
    offers=defaultdict(dict)
    for q in row.get('offers',[]):
        line,odds=q.get('line'),q.get('odds')
        if (q.get('bookKey') in BOOK_NAMES and q.get('selection') in (row['away'],row['home'])
            and isinstance(line,(int,float)) and not isinstance(line,bool) and isfinite(line)
            and type(odds) is int and abs(odds)>=100):
            offers[q['bookKey']][q['selection']]=q
    for book in BOOK_NAMES:
        pair=offers[book]
        if len(pair)==2 and pair[row['home']]['line']==-pair[row['away']]['line']:
            return book,pair
    return None,{}


def win_threshold(row, pair):
    favorite=next((team for team in (row['away'],row['home']) if pair[team]['line']<0),None)
    if not favorite:
        return 'At pick’em, the game winner covers.'
    points=abs(pair[favorite]['line'])
    push=f' A {points:g}-point win pushes.' if float(points).is_integer() else ''
    return f'A {favorite} win by {floor(points)+1} or more covers.{push}'


def saved_movement(row, book, pair):
    """Render only comparable, timestamped same-book observations."""
    home=row['home']
    saved=timestamp((pair.get(home) or {}).get('providerUpdatedAt'))
    if not saved:
        return '<p>Not enough comparable saved quotes to verify movement.</p>'
    current=pair[home]
    moves=row.get('moves') or []
    m=next((m for m in moves if m.get('bookKey')==book and m.get('selection')==home
            and m.get('kind') in ('spread','price')
            and m.get('toLine')==current['line'] and m.get('toOdds')==current['odds']
            and (start:=timestamp(m.get('fromUpdatedAt'))) and start<saved
            and timestamp(m.get('toUpdatedAt'))==saved),None)
    if m is None:
        return '<p>No material move verified for this saved quote. That doesn’t mean the market stayed put.</p>'
    earlier,later=time(m['fromUpdatedAt']),time(m['toUpdatedAt'])
    heading=f'{home} at {BOOK_NAMES[book]}'
    pre=f'{m["fromLine"]:+g} ({m["fromOdds"]:+d})'
    post=f'{m["toLine"]:+g} ({m["toOdds"]:+d})'
    details=(f'<div class="trend-labels"><span>Earlier: {esc(pre)}<br>{earlier}</span>'
             f'<span>Latest saved: {esc(post)}<br>{later}</span></div>')
    if m['kind']=='price':
        return f'<p>{esc(heading)}: payout changed; spread held.</p>'+details+'<p>No verified explanation for the move.</p>'
    dir_=m['toLine']>m['fromLine']
    y1,y2=(30,8) if dir_ else (8,30)
    chart=(f'<svg viewBox="0 0 180 38" preserveAspectRatio="none" aria-hidden="true">'
           f'<path d="M5 {y1} L175 {y2}" stroke="currentColor" stroke-width="2" fill="none" vector-effect="non-scaling-stroke"/>'
           f'<circle cx="5" cy="{y1}" r="3" fill="currentColor"/><circle cx="175" cy="{y2}" r="3" fill="currentColor"/></svg>')
    conflict=any(other.get('kind')=='spread' and other.get('selection')==home and other.get('bookKey')!=book
                 and (other['toLine']>other['fromLine'])!=dir_ for other in moves)
    note=' Another tracked book moved the other way.' if conflict else ''
    return (f'<figure class="line-history"><figcaption>{esc(heading)} · two saved spread observations, not the opener</figcaption>'
            f'{chart}{details}</figure><p>No verified explanation for the move.{note}</p>')


def college_brief(row):
    sourced=bool(row.get('collegeNote'))
    book,pair=college_reference(row)
    if sourced and pair:
        title='No pick · matchup reviewed'
        explanation='The official notes give a case for both sides, but not enough to say either side is undervalued at these prices.'
    elif not pair:
        title='No read · incomplete market'
        explanation='Juju hasn’t saved a complete two-way quote from one book for this game.'
    else:
        title='No read · matchup evidence missing'
        explanation='Juju only has the market here. That’s not a recommendation to bet or a conclusion that there’s no value.'
    out=[f'<div class="verdict-panel"><h3>{esc(title)}</h3><p>{esc(explanation)}</p></div>']
    out.append('<div class="college-part"><h3>The matchup case</h3>')
    if sourced:
        out.append(reasoning({**row,'writeup':row['collegeNote']}))
        if row.get('collegeDiscovery'):
            source_label='Research added' if row.get('collegeContextAddedLater') else 'Source checked'
            out.append(f'<p class="stamp">{source_label} {time(row.get("collegeSourceCheckedAt"))} · {sources([row["collegeDiscovery"]])}</p>')
    else:
        out.append('<p>No verified matchup write-up for this game. A line or price move alone doesn’t explain who will cover.</p>')
    out.append('</div>')
    if pair:
        captured=time(row.get('savedAt'))
        legs=''.join(f'<div><strong>{esc(team)}</strong> {pair[team]["line"]:+g} ({pair[team]["odds"]:+d})</div>'
                     for team in (row['away'],row['home']))
        out.append(f'<div class="college-part"><h3>{esc(BOOK_NAMES[book])} · saved spread</h3><div class="quote-pair">{legs}</div>'
                   f'<p class="stamp">Saved {captured}. Not a live offer.</p><p>{esc(win_threshold(row,pair))}</p></div>')
    out.append('<div class="college-part"><h3>What would change it</h3>')
    reason=('Verify the expected rotations and compare how the teams perform against similar opponents and at a similar pace. Then recheck the current spread and price.'
            if sourced else 'Start with verified lineup and matchup evidence, then check a current two-way offer.')
    out.append(f'<p>{esc(reason)} No price trigger or cover probability is validated for this game.</p></div>')
    if book:
        out.append('<details class="college-part"><summary>Saved line movement</summary>'+saved_movement(row,book,pair)+'</details>')
    return ''.join(out)





def passing_angles(row):
    """Compare both directions before calling one a research angle, never a spread edge."""
    data=row.get('nflMatchupStats') or {}
    if data.get('usedInForecast') is not False or not data.get('source'):
        return []
    teams=data.get('teams',{})
    pairs=[]
    for team,opp in ((row['away'],row['home']),(row['home'],row['away'])):
        attack,defense=teams.get(team,{}),teams.get(opp,{})
        if not all(key in block for block,key in ((attack,'passOff'),(defense,'passAllowed'))):
            return []
        if attack['passOff']>.025 and defense['passAllowed']>.025:
            pairs.append((team,opp,attack,defense))
    return pairs


def matchup_stat_take(row):
    angles=passing_angles(row)
    if len(angles)==2:
        return 'Both offenses have a historical passing angle. Neither matchup by itself resolves the spread.'
    if len(angles)==1:
        team,opp,attack,defense=angles[0]
        return (f'{team} passed better than average ({attack["passOff"]:+.2f} points per dropback), '
                f'while {opp} allowed more than average ({defense["passAllowed"]:+.2f}), after adjusting for opponents. '
                'That is a matchup argument, not proof it is undervalued at this spread.')
    return ''


def card_why(row, college, fallback):
    if college:
        notes=row.get('collegeNote') or []
        if len(notes)>=2 and all(note.get('sources') for note in notes[:2]):
            return ' vs. '.join(note['title'].split(': ',1)[-1].capitalize() if i==0 else note['title'].split(': ',1)[-1]
                                for i,note in enumerate(notes[:2]))+'. Team notes don’t establish a spread edge.'
        return 'Matchup case not verified.' if not notes else 'Open the sourced matchup notes.'
    if row['league']=='nfl':
        update=(row.get('nflLineupUpdates') or [None])[0]
        if update:
            return f"{update['player']} is out. Juju hasn’t confirmed who starts in his place or measured the impact on the spread."
        if any(e.get('position')=='QB' and e.get('status') in ('Doubtful','Questionable') for e in current_evidence(row)):
            return fallback
        angles=passing_angles(row)
        if len(angles)==1:
            team,opp,_,_=angles[0]
            return f'Prior passing stats favor {team} against {opp}. No cover forecast at this line.'
        if len(angles)==2:
            return 'Both teams have a passing matchup to exploit. No cover forecast at this line.'
        if row.get('nflMatchupStats') and fallback.startswith('Juju has saved spreads'):
            return 'Prior passing numbers don’t point clearly to one side. No cover forecast at this line.'
    return fallback


def matchup_stat_section(row):
    stats=row.get('nflMatchupStats')
    if not stats or stats.get('usedInForecast') is not False:
        return ''
    away,home=row['away'],row['home']
    teams=stats.get('teams',{})
    if any(t not in teams for t in (away,home)):
        return ''
    out=[f'<details class="college-part"><summary>Passing matchup &amp; protection</summary>'
         f'<p class="stamp">Completed games through Week {stats["week"]}. Research only; not used in a cover forecast.</p>']
    for team,opp in ((away,home),(home,away)):
        t,o=teams[team],teams[opp]
        protection=(f'{team}: sacks allowed on {t["sackTakenRate"]:.1%} of dropbacks. '
                    f'{opp}: sacks on {o["sackMadeRate"]:.1%} of opposing dropbacks.')
        read=(f'{team}’s passing offense was {t["passOff"]:+.2f} EPA per dropback versus league average, '
              f'while {opp}’s pass defense allowed {o["passAllowed"]:+.2f} versus average after adjusting for opponents.')
        out.extend([f'<div class="brief"><h3>{esc(team)} passing offense</h3><p>{esc(read)}</p>',
                    f'<p>{esc(protection)} {t["games"]} prior games for this offense.</p></div>'])
    out.append('<p class="stamp">EPA estimates the points a play adds. Sack rates are descriptive; sacks are not the same as pressure rate and do not isolate the offensive line.</p>')
    out.append(f'<p class="stamp">Stats snapshot {time(stats.get("observedAt"))} · {sources([stats["source"]])}</p>')
    return ''.join(out)+'</details>'


def nfl_brief(row):
    """Research status, exact quote, decision driver, and the next verified update."""
    book,pair=college_reference(row)
    evidence=current_evidence(row)
    statuses=[e for e in evidence if e.get('kind')=='availability']
    update=(row.get('nflLineupUpdates') or [None])[0]
    covered={e.get('team') for e in statuses}
    qbs=[e for e in statuses if e.get('position')=='QB'
         and e.get('status') in ('Out','Doubtful','Questionable')]
    open_qb=next((e for e in qbs if e['status']!='Out'),None)
    if not pair:
        title,why='No read · incomplete market','No complete saved spread from one book.'
    elif update:
        title='Lineup update · QB ruled out'
        why=f"The NFL’s updated report lists {update['player']} out. Juju hasn’t verified the replacement starter. No pick."
    elif open_qb:
        title='Watch · quarterback status'
        why=f"{display_player(open_qb['player'])} was listed {open_qb['status'].lower()}. No pick or measured impact on the spread."
    elif covered:
        title,why='No pick · lineup research available','Verified player statuses give matchup context but don’t establish an edge at this price.'
    else:
        title,why='No read · lineup evidence missing','No verified player statuses attached. That does not mean both teams are healthy.'
    out=[f'<div class="verdict-panel"><h3>{esc(title)}</h3><p>{esc(why)}</p></div>']
    reason=(f"{display_player(qbs[0]['player'])} ({qbs[0]['team']}) was listed {qbs[0]['status'].lower()}. "
            "The matchup question is who takes the snaps and how that quarterback and protection match the opposing pass rush. "
            "The injury report alone does not establish the starter or a point adjustment.") if qbs else (
            'The official report lists player statuses, not how much they move the line.' if covered else
            'Juju doesn’t have a verified lineup angle to use here.')
    src=[e['sourceUrl'] for e in qbs[:1] if e.get('sourceUrl')]
    angle=matchup_stat_take(row)
    stats=row.get('nflMatchupStats') or {}
    stat_source=[stats['source']] if stats.get('source') else []
    protection=''
    if qbs and stats.get('usedInForecast') is False:
        off=qbs[0]['team']
        defense=row['away'] if off==row['home'] else row['home']
        rates=stats.get('teams',{})
        taken=rates.get(off,{}).get('sackTakenRate')
        made=rates.get(defense,{}).get('sackMadeRate')
        if taken is not None and made is not None and stat_source:
            protection=(f'{off} took sacks on {taken:.1%} of dropbacks; {defense} got sacks on {made:.1%} of '
                        'opposing dropbacks. Those are past team rates, not a projection for the replacement quarterback.')
    out.append(f'<div class="college-part"><h3>The matchup case</h3><p>{esc(reason)}</p>{sources(src)}'
               +(f'<p>{esc(angle)}</p>' if angle else '')
               +(f'<p>{esc(protection)}</p>' if protection else '')
               +(sources(stat_source) if angle or protection else '')+'</div>')
    if pair:
        legs=''.join(f'<div><strong>{esc(team)}</strong> {pair[team]["line"]:+g} ({pair[team]["odds"]:+d})</div>'
                     for team in (row['away'],row['home']))
        out.append(f'<div class="college-part"><h3>{esc(BOOK_NAMES[book])} · saved spread</h3><div class="quote-pair">{legs}</div>'
                   f'<p class="stamp">Saved {time(row.get("savedAt"))}. Not a live offer.</p><p>{esc(win_threshold(row,pair))}</p></div>')
    needs='Verify game-day actives, the starting quarterback and protection, then check the current spread.' if qbs else (
          'Verify both teams’ game-day availability and check the current spread; a line move alone is not a reason to pick a side.')
    needs=(row.get('nflNextCheck') or {}).get('detail') or needs
    out.append(f'<div class="college-part"><h3>What would change it</h3><p>{esc(needs)}</p></div>')
    if statuses:
        details=[b for b in (narrative({**row,'evidence':evidence}) if update else (row.get('writeup') or narrative(row))) if b['title'].endswith('what could change the matchup')
                 or b['title'] in ('What’s missing','Kickoff weather')]
        if details:
            out.append('<details class="college-part"><summary>Official evidence by team</summary>'+reasoning({**row,'writeup':details})+'</details>')
    out.append(matchup_stat_section(row))
    if book:
        out.append('<details class="college-part"><summary>Saved line movement</summary>'+saved_movement(row,book,pair)+'</details>')
    return ''.join(out)



def research_checks(row):
    """Counts available evidence. The numerator never estimates or ranks an edge."""
    _,pair=college_reference(row)
    offers=bool(pair) and all(timestamp(q.get('providerUpdatedAt')) for q in pair.values())
    teams={row['home'],row['away']}
    statuses={e.get('team') for e in row.get('evidence',[])
              if e.get('kind')=='availability' and e.get('sourceUrl') and timestamp(e.get('checkedAt') or e.get('observedAt'))}
    nfl=row.get('nflMatchupStats') or {}
    matchup=bool(nfl.get('source') and timestamp(nfl.get('observedAt')) and teams<=nfl.get('teams',{}).keys())
    matchup=matchup or bool(row.get('collegeNote') and row.get('collegeDiscovery') and timestamp(row.get('collegeSourceCheckedAt')))
    matchup=matchup or any(e.get('kind')=='rest' and e.get('scheduleUrl') and e.get('team') in teams
                          and timestamp(e.get('observedAt') or e.get('checkedAt')) for e in row.get('evidence',[]))
    confirmed={lineup.get('team') for lineup in row.get('confirmedLineups',[]) if lineup.get('sourceUrl')
               and timestamp(lineup.get('checkedAt')) and lineup.get('verified') is True}
    return [('Two-sided saved spread',offers),('Availability reports for both teams',teams<=statuses),
            ('Sourced matchup context',matchup),('Game-day lineups confirmed',teams<=confirmed)]


def research_score(row):
    checks=research_checks(row)
    n=sum(bool(value) for _,value in checks)
    items=''.join(f'<li>{esc(label)}: {"Verified" if passed else "Not verified"}</li>' for label,passed in checks)
    return (f'<div class="college-part"><p><strong>Research coverage: {n}/4 checks</strong><br>'
            '<span class="stamp">Cover prediction: not validated</span></p>'
            '<details><summary>What counts toward this score?</summary>'
            f'<ul>{items}</ul><p class="stamp">This measures evidence we verified, not the chance either side covers.</p></details></div>')


def match_anchor(row):
    return 'game-'+str(row.get('eventId') or '')


def matchup(row, college=False):
    stamp=f'<span data-tip="{esc(row.get("researchCutoff") or row["kickoff"])}">Saved pregame research</span>'
    name=f'{row["away"]} at {row["home"]}'
    label, takeaway=brief_summary(row)
    if not college and row.get('nflLineupUpdates'):
        label='Lineup update · No pick'
    coverage='sourced' if row.get('collegeNote') else 'market'
    if college and coverage=='market':
        label='Spreads only · No read'
    elif college:
        label='Matchup context · No pick'
    college_attrs=(f' data-college-tip="{esc(row.get("researchCutoff") or row["kickoff"])}" data-teams="{esc(name)}" data-coverage="{coverage}"' if college else '')
    nfl_anchor=f' id="{esc(match_anchor(row))}"' if row['league']=='nfl' and row.get('eventId') else ''
    lead=card_why(row,college,takeaway)
    slate_attr='' if college else f' data-brief-league="{esc(row["league"])}"'
    out=[f'<details class="match"{college_attrs}{nfl_anchor}{slate_attr}><summary><span class="name">{esc(name)}</span><span class="sub muted">{esc(label)} · {stamp}</span>'
         f'<span class="card-why"><strong>Why:</strong> {esc(lead)}</span></summary><div class="match-body">']
    match_time=time(row.get('officialTip') or row['kickoff'])
    if college or row['league']=='nfl':
        out.append(college_brief(row) if college else nfl_brief(row))
        out.append(f'<p class="stamp">Scheduled start {match_time}</p>')
    else:
        out.append(f'<p class="take">{esc(takeaway)}</p><p class="stamp">Scheduled start {match_time}<br>Quotes saved {time(row["savedAt"])}</p>')
        blocks=row.get('writeup') or narrative(row)
        def priority(block):
            title=block['title']
            return 0 if title.endswith('what could change the matchup') else 1 if title=='What changed' else 2
        out.append(reasoning({**row,'writeup':sorted(blocks,key=priority)}))
    out.append(research_score(row))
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
    if row.get('laterCollegeContext'):
        later=row['laterCollegeContext']
        bits.append('<details><summary>Research added before tip</summary>'
                    f'<p class="stamp">Checked {time(later["collegeSourceCheckedAt"])}. The original saved prices above are unchanged.</p>'
                    +reasoning({**later,'writeup':later['collegeNote']})+'</details>')
    return ''.join(bits)+f'<p class="stamp">Quotes saved {time(offer["capturedAt"])} · {sources([offer["resultSourceUrl"]])}</p></div></details>'




def nfl_watch_list(rows, now):
    candidates=[r for r in rows if timestamp(r.get('kickoff')) and timestamp(r['kickoff'])>now and
                r.get('eventId') and (r.get('nflNextCheck') or {}).get('kind')=='confirm_quarterback']
    if not candidates:
        return ''
    out=['<section class="verdict-panel" data-watch-queue><h3>Lineup questions to resolve</h3>'
         '<p class="stamp">Research priorities, not picks.</p>']
    for row in sorted(candidates,key=lambda r:r['kickoff'])[:4]:
        task=row['nflNextCheck']
        out.append(f'<p class="schedule-game" data-game-start="{esc(row["kickoff"])}">'
                   f'<a data-open-game data-watch-tip="{esc(row["kickoff"])}" href="#{esc(match_anchor(row))}">{esc(task["player"])} · {esc(row["away"])} at {esc(row["home"])}</a></p>')
    return ''.join(out)+'</section>'


def coverage_caption(group):
    c=group.get('coverage')
    if not c:
        return ''
    if c['marketSnapshotStatus']=='not_collected':
        feed='No saved market scan. No conclusion about what games are available.'
    elif c['marketSnapshotStatus']=='refresh_failed':
        feed='Market refresh failed. Earlier saved research is shown when available.'
    else:
        feed='Latest market scan is a saved snapshot, not a live quote.'
    when=c.get('marketSnapshotAt')
    stats=(f'<p>When checked, {c["withVerifiedContext"]} of {c["upcomingBriefs"]} saved briefs had verified context. '
           f'{c.get("withLinkedResearch", 0)} had source-linked AI research. '
           f'{c["marketOnly"]} show market data only.</p>') if c['upcomingBriefs'] else ''
    return (f'<div class="college-part" aria-label="Research coverage">{stats}<p class="stamp">{feed}'
            +(f' Scan saved {time(when)}.' if when else '')+'</p></div>')


def private_test_leans(rows):
    """Render archived shadow outputs only when explicitly requested by the owner preview."""
    if not rows:
        return ''
    out=['<section class="verdict-panel" id="test-leans"><h3>Test leans · not picks</h3>'
         '<p>Unvalidated forecasts on saved spreads. Not live prices or betting recommendations. '
         'These were frozen before kickoff but after the evaluation cutoff.</p>']
    n=0
    for r in rows:
        model,market=r['model'],r['market']
        if any(not all(isinstance(x,(float,int)) and isfinite(x) and 0<=x<=1 for x in p.values())
               or not {'cover','loss','push'}<=p.keys() or abs(sum(p.values())-1)>1e-6 for p in (model,market)):
            continue
        home=model['cover']>model['loss']
        if abs(model['cover']-model['loss'])<1e-8:
            continue
        q=r['quote'] if home else r['oppositeQuote']
        key='cover' if home else 'loss'
        push=(f' · {model["push"]:.0%} push' if model['push'] else '')
        out.append(f'<div class="brief"><h3>{esc(q["selection"])} {q["line"]:+g} ({q["odds"]:+d})</h3>'
                   f'<p>Model {model[key]:.1%} cover · market-only {market[key]:.1%}{push}</p>'
                   f'<p class="stamp">{esc(BOOK_NAMES.get(q["bookKey"],q["bookKey"]))} · saved '
                   f'{time(q["capturedAt"])} · forecast frozen {time(r["frozenAt"])}</p></div>')
        n+=1
    return ''.join(out)+'</section>' if n else ''


def render(report, now=None):
    if report.get('recommendationsEnabled') is not False:
        raise ValueError('This research-only view cannot publish active picks.')
    now=now or datetime.now(timezone.utc)
    total=sum(len(x['decisions']) for x in report['leagues'].values())
    grades=sum(len(x.get('recentGrades',x['settlements'])) for x in report['leagues'].values())
    grade_text=(f' · {grades} graded saved research '+('record' if grades==1 else 'records')) if grades else ' · No finals graded in this report'
    is_live=report.get('mode')=='live'
    mode='Scheduled research run' if is_live else 'Replay of real saved data'
    default=report.get("defaultLeague") if report.get("defaultLeague") in SPORTS else "ncaab"
    out=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Juju · Research</title><style>{CSS}</style><main data-default-league="{default}">',
         '<header><div class="brand">juju.</div><a class="demo" href="/demo.html">Sample demo</a></header>',
         '<div class="hero"><p class="kicker">PRIVATE RESEARCH BETA</p><h1>Pregame briefing</h1>'
         '<p class="state">See what Juju verified, what changed, and what it still needs to check. No live picks or validated cover forecasts.</p>'
         f'<p class="stamp">{mode} · {time(report["startedAt"])}<br>{total} matchup briefs{grade_text}. Saved, not live.</p></div>']
    out.append('<nav aria-label="League">'+''.join(f'<a class="filter" href="#{k}">{title}</a>' for k,title in SPORTS.items())+'</nav>')
    for league,title in SPORTS.items():
        group=report['leagues'][league]
        out.append(f'<section class="panel" id="{league}"><h2>{title}</h2>'+coverage_caption(group))
        if group.get('savedResearchAt'):
            out.append(f'<p class="stamp">Research snapshot: {time(group["savedResearchAt"])}</p>')
        if league=='nfl':
            out.append(nfl_watch_list(group['decisions'],now))
            out.append(private_test_leans(group.get('ownerOnlyLateShadowLeans',[])))
            shadow=group.get('shadowSummary') or {}
            if shadow.get('frozen'):
                out.append(f'<details class="end"><summary>Forecast validation</summary>'
                           f'<p>{esc(shadow["frozen"])} test forecasts were saved before kickoff. '
                           f'{esc(shadow["sameCutoff"])} met the evaluation cutoff. '
                           'Late forecasts are graded separately. These are not picks.</p></details>')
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
            upcoming_briefs, previous_briefs=[],[]
            for row in sorted(group['decisions'],key=lambda r:r['kickoff']):
                tip=timestamp(row.get('researchCutoff') or row['kickoff'])
                (upcoming_briefs if tip and tip>now else previous_briefs).append(matchup(row))
            out.append(f'<h3 class="end">Pregame briefs</h3><div id="current-{league}">{"".join(upcoming_briefs)}</div>'
                       f'<p class="muted" data-empty-briefs="{league}"{" hidden" if upcoming_briefs else ""}>No upcoming matchup briefs in this snapshot.</p>')
            out.append(f'<details class="end" data-archive-wrapper{" hidden" if not previous_briefs else ""}>'
                       f'<summary>Pregame archive</summary><div id="past-{league}">{"".join(previous_briefs)}</div></details>')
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
    p.add_argument('--nfl-team-stats',type=Path,help='Private local nflverse prior-week team stats CSV.')
    p.add_argument('--nfl-stats-schedule',type=Path,help='NFL schedule CSV for exact fixture joins.')
    p.add_argument('--nfl-stats-as-of',help='Verified upstream UTC timestamp of the selected team-stats artifact.')
    a=p.parse_args()
    fields=(a.nfl_team_stats,a.nfl_stats_schedule,a.nfl_stats_as_of)
    if any(fields) and not all(fields):
        p.error('Provide all three NFL stats arguments together.')
    if a.nfl_stats_as_of and not timestamp(a.nfl_stats_as_of):
        p.error('NFL stats artifact timestamp must include its timezone.')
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
    if all(fields):
        now=datetime.now(timezone.utc)
        stats=MatchupStats(read_rows(a.nfl_stats_schedule),read_rows(a.nfl_team_stats),timestamp(a.nfl_stats_as_of))
        for row in report['leagues']['nfl']['decisions']:
            signal=stats.for_game(row,now)
            if signal:
                row['nflMatchupStats']=signal
    a.output.write_text(render(report),encoding='utf-8')


if __name__=='__main__':
    main()
