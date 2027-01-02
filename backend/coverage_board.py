"""Private, read-only diagnostics for upcoming fixtures."""
from collections import Counter, defaultdict
from datetime import timedelta
from html import escape

from .basketball_shadow_margin import CONFIG
from .briefing import active_quotes
from .card_brief import spread_index, research_line
from .fixture_coverage import known_rows, conflicting, identity
from .historical_finals import as_of_finals
from .pregame_features import _pairs
from .providers import timestamp
from .schedule_feed import ET, court, normalize
from .shadow_cycle import WINDOW
from .validation import EVALUATED
from .web_research import filtered_report, matches_game, needs_refresh


def recent_by_event(db, provider, now):
    result = {}
    for item in db.recent(provider, limit=500):
        row = item['data']
        if not row.get('sample') and timestamp(item['ingestedAt']) <= now:
            result.setdefault((row.get('league'), row.get('eventId')), row)
    return result


def _window(db):
    value = ((db.latest('scheduler-receipt','worker') or {}).get('data') or {}).get('researchWindowMinutes')
    return value if type(value) is int and value in (110, 165) else 110


def coverage(db, now):
    window = _window(db)
    reports = recent_by_event(db, 'web-research', now)
    games, totals = [], {}
    for league in ('nba','ncaab','nfl'):
        rows = [r for r in known_rows(db, league, now)
                if now < timestamp(r['kickoff']) <= now + timedelta(hours=24)]
        conflicts = conflicting(rows)
        counts = Counter()
        if league in CONFIG:
            finals, evidence = as_of_finals(db, league, now, CONFIG[league][0])
            totals[league] = evidence['historyGames']
            counts.update(normalize(g[k]) for g in finals for k in ('home','away'))
        saved = recent_by_event(db, 'agent-validation-' + league, now)
        snap = db.latest('odds', league + ':spreads')
        if snap and (snap['data'].get('sample') or timestamp(snap['ingestedAt']) > now):
            snap = None
        index = spread_index(snap, now)
        offers = defaultdict(list)
        for q in active_quotes(snap, now).values():
            offers[q['eventId']].append(q)
        for row in rows:
            event = row['eventId']
            tip = timestamp(row['kickoff'])
            cutoff_tip = timestamp(row.get('researchCutoff')) or tip
            left = cutoff_tip - now
            ambiguous = identity(row) in conflicts
            pair = not ambiguous and bool(_pairs(offers[event], row, now))
            report = filtered_report(reports.get((league, event)))
            research = 'Later' if tip - now > timedelta(minutes=window) else 'Missing'
            if not ambiguous and matches_game(report, row):
                if report.get('state') == 'live' and report.get('verification'):
                    research = 'Refresh due' if needs_refresh(report, now, research_line(row,index)) else 'Current'
                else:
                    research = 'Unavailable'
            history, venue = '—', '—'
            if league in CONFIG:
                h, a = (counts[normalize(row[k])] for k in ('home','away'))
                history = f'{a} / {h}'
                venue = (court(db, row, now) or {}).get('site','Unknown').title()
            result = saved.get((league,event))
            if ambiguous or (result and not matches_game(result, row)):
                state = 'Identity conflict'
            elif result:
                state = 'Evaluated' if result['status'] in EVALUATED else result.get('reason','held').replace('_',' ').capitalize()
            elif left > WINDOW[1]:
                state = 'Opens ' + (cutoff_tip - WINDOW[1]).astimezone(ET).strftime('%I:%M %p')
            elif left < WINDOW[0]:
                state = 'Window missed'
            elif row.get('scheduleOnly'):
                state = 'No saved brief'
            else:
                state = 'Awaiting validation' if pair else 'Needs current pair'
            gaps = []
            if not result and not ambiguous:
                if row.get('scheduleOnly'):
                    gaps.append('No saved brief')
                if league in CONFIG:
                    if totals[league] < 20:
                        gaps.append('League history below 20')
                    if min(a,h) < CONFIG[league][2]:
                        gaps.append('Team history below 3')
                    if venue == 'Unknown':
                        gaps.append('Site unconfirmed')
            source = {'saved_brief':'Saved brief', 'provider_schedule':'Odds listing',
                      'verified_archived_schedule':'Archived schedule', 'public_scoreboard':'Public schedule'}[row['fixtureSource']]
            games.append(dict(source=source, league=league.upper(), tip=tip, matchup=row['away']+' vs '+row['home'],
                              pair=pair, research=research, history=history, venue=venue, state=state, gaps=gaps))
    return sorted(games,key=lambda g:g['tip']), totals


def collection_summary(db, now):
    from .cadence_replay import _latest_dispatch
    last = (db.latest('scheduler-receipt','worker') or {}).get('data') or {}
    started = timestamp(last.get('startedAt'))
    if not started or started > now:
        return 'No completed collection run recorded.'
    slot = _latest_dispatch(now)
    if last.get('status') not in ('ok','budget_blocked','held') or last.get('validationStatus') != 'ok':
        state = 'Check worker failure'
    elif started < slot and now >= slot + timedelta(minutes=10):
        state = 'Latest slot has no completion yet'
    elif started < slot:
        state = 'Waiting for this slot to finish'
    elif last.get('status') != 'ok':
        state = 'Market collection held'
    else:
        state = 'Collection completed'
    parts = [state, f'Last completed run started {started.astimezone(ET):%a %I:%M %p} ET']
    for league, result in (last.get('seasonArchive') or {}).items():
        count = result.get('games')
        note = f'{count} finals' if type(count) is int else 'unavailable'
        parts.append(f'{league.upper()} season archive: {note}')
    for league, result in (last.get('trainingResults') or {}).items():
        if 'windowDays' in result:
            parts.append(f"{league.upper()} history: {result['successfulDates']} dates checked, "
                         f"{result['pendingRetry']} to retry, {result['unseenDates']} remaining")
        until = timestamp(result.get('backfillHeldUntil'))
        if until and until > now:
            parts.append(f"{league.upper()} daily history paused until {until.astimezone(ET):%I:%M %p} ET "
                         f"({result.get('holdReason', 'source unavailable')})")
    return ' · '.join(parts)


def render(db, now, *, history=False):
    review = (recent_forecasts(db, now) if history else
              '<a href="/api/ops/coverage?history=true">Review forecasts and grades from the last 24 hours</a>')
    games, totals = coverage(db, now)
    stats = [(len(games),'Listed'), (sum(g['pair'] for g in games),'Fresh spreads'),
             (sum(g['research']=='Current' for g in games),'Current reports'),
             (sum(g['state']=='Evaluated' for g in games),'Evaluated')]
    cards = ''.join(f'<div><b>{n}</b>{label}</div>' for n,label in stats)
    sources = Counter(g['source'] for g in games)
    breakdown = ' · '.join(f'{key} {value}' for key,value in sorted(sources.items()))
    body = []
    for g in games:
        cells = [('Spread', 'Current' if g['pair'] else 'No fresh pair'), ('Research',g['research']),
                 ('Venue',g['venue']), ('Finals',g['history']), ('Validation',g['state'])]
        fields = ''.join(f'<span><small>{label}</small><strong>{escape(value)}</strong></span>' for label,value in cells)
        if g['gaps']:
            fields += '<small class="gaps">' + ' · '.join(g['gaps']) + '</small>'
        when = g['tip'].astimezone(ET).strftime('%a %I:%M %p')
        body.append(f'<article><div><small>{g["league"]} · {when} · {g['source']}</small>{escape(g["matchup"])}</div>{fields}</article>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Juju | Game coverage</title>
<style>
body{{background:#091622;color:#f2f7ff;font:16px system-ui;margin:auto;max-width:1150px;padding:4vw}}
header,article{{display:grid;gap:14px;padding:18px 0}}
header{{grid-template-columns:repeat(4,1fr)}}header div{{background:#143047;padding:14px;border-radius:12px}}
b{{display:block;color:#79edca;font-size:1.9rem}}p,small{{color:#b1c6d9;line-height:1.5}}
small{{display:block;margin-bottom:4px}}article{{grid-template-columns:2.6fr 1fr 1fr 1fr .8fr 1.5fr;border-top:1px solid #294256;overflow-wrap:anywhere}}
.gaps{{grid-column:1/-1;color:#ffcc87}}strong{{font-size:.92rem}}a{{color:#79edca}}
@media(max-width:860px){{header,article{{grid-template-columns:1fr 1fr}}article div,article span:last-child{{grid-column:1/-1}}}}
</style><main><small>JUJU / OPERATOR</small><h1>Game coverage</h1>
<p>Next 24 hours · {now.astimezone(ET):%b %d, %I:%M %p} ET · <a href="/api/ops/coverage">Refresh</a></p>
<p>{escape(collection_summary(db, now))}</p><header>{cards}</header>{review}<p>{breakdown}</p><p>Each game is grouped by how it was found. A saved brief can have expired prices.
Saved data only. A fresh spread requires both sides at one book.
Research opens {_window(db)} minutes before tip. Validation runs 75–60 minutes before tip.
An evaluation can result in a pass. Picks remain private.</p>
<p>Training finals · NBA {totals['nba']} · NCAAB {totals['ncaab']}. Minimum 20 per league and 3 per team.
Team counts appear away / home. Venue shows the latest scoreboard observation.</p>
{''.join(body) or '<p>No upcoming fixtures observed.</p>'}</main></html>"""


def recent_forecasts(db, now):
    """Use the audited result join. A graded market observation is not a forecast."""
    from .validation import report
    from .forecast_status import REASONS
    sections = []
    for league in ('nba','ncaab','nfl'):
        result = report(db, league, now, days=1)
        waiting = result['pendingGrades']
        total = result['forecastedGames']
        missing = result['fixtureCoverage']['missingRegistration']
        fixtures = result['fixtureCoverage']
        if not (result['registeredGames'] or fixtures['observedGames'] or result['ambiguousRegistrations']):
            continue
        reasons = ' '.join(f'{n} × {escape(REASONS.get(reason, reason.replace("_"," ")))}'
                           for reason,n in Counter(result['abstentionReasons']).most_common())
        issues = [(missing,'missing registrations'), (fixtures['lateDiscovery'],'late discoveries'),
                  (fixtures['ambiguousIdentity'],'ambiguous fixtures'),(result['ambiguousRegistrations'],'ambiguous registrations'),
                  (result['invalidGrades'],'invalid grades'),(result['duplicateGrades'],'duplicate grades')]
        warnings = [f'{n} {label}' for n,label in issues if n]
        if result.get('duplicateScheduleListings'):
            warnings.append(f"Duplicate schedule listings excluded · {result['duplicateScheduleListings']}")
        if result['validationHistoryLimited'] or fixtures['historyLimitReached']:
            warnings.append('History limit reached')
        sections.append(f'<p><strong>{league.upper()}</strong> · {total} forecasts · {total-waiting} graded'
                        f' · {waiting} pending · {result["abstainedGames"]} skipped'
                        f'<small>{reasons}</small><small class="gaps">{" · ".join(warnings)}</small></p>')
    return ('<details open><summary>Forecasts for games started in the last 24 hours</summary>'
            + (''.join(sections) or '<p>No registrations or missed checks found.</p>') + '</details>')
