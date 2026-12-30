"""Bounded three-league research cycle. No wagers, generated claims, or model picks."""
import argparse
from collections import defaultdict
from datetime import timedelta
from contextlib import nullcontext
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from .briefing import active_quotes
from .college_matchup_notes import OfficialNotes
from .agent_schedule import upcoming
from .agent_writeup import evidence_moves, narrative, teams_without_availability
from .basketball_research import college_context, nba_rotation
from .clv import attach_settlement_clv
from .injuries import InjuryReader, SOURCE as NFL_INJURIES
from .live_pilot import LEAGUES, available_credits
from .nba_injuries import ET, collect_report, for_game
from .nba_schedule import back_to_back, collect_schedule, official_game
from .next_check import next_check
from .providers import ProviderError, Providers, SPORTS, timestamp
from .learning import current_champion, ensure_lifecycle
from .reasoning import brief as grounded_brief
from .research_pipeline import run_pipeline
from .shadow_cycle import freeze_shadow
from .store import BudgetExceeded, Store, utcnow
from .weather import collect_weather

ODDS_SOURCE = 'https://the-odds-api.com/liveapi/guides/v4/'
CAPTURE_WINDOW = timedelta(hours=28)
RESULT_WINDOW = timedelta(days=2)
EVIDENCE_MAX_AGE = timedelta(minutes=15)


def event_identity(q):
    start = timestamp(q.get('kickoff'))
    event, home, away = (q.get(k) for k in ('eventId', 'home', 'away'))
    if start and all(isinstance(v, str) and v for v in (event, home, away)) and home != away:
        return event, home, away, start
    return None


def normalize_finals(raw, league, at):
    if not isinstance(raw, list):
        raise ProviderError('Scores response was not a list.')
    rows, dup = {}, set()
    for event in raw:
        if not isinstance(event, dict) or event.get('sport_key') != SPORTS[league] or event.get('completed') is not True:
            continue
        ident = event_identity({'kickoff': event.get('commence_time'), 'eventId': event.get('id'),
                                'home': event.get('home_team'), 'away': event.get('away_team')})
        if not ident:
            continue
        event_id, home, away, kickoff = ident
        updated = timestamp(event.get('last_update'))
        if not updated or not kickoff < updated <= at or not 0 < (at-kickoff).total_seconds() <= RESULT_WINDOW.total_seconds():
            continue
        score, values = {}, event.get('scores')
        if not isinstance(values, list) or len(values) != 2:
            continue
        for row in values:
            if not isinstance(row, dict):
                continue
            team, value = row.get('name'), str(row.get('score'))
            if isinstance(team, str) and team in (home, away) and re.fullmatch(r'[0-9]{1,3}', value):
                score[team] = int(value)
        if set(score) != {home, away}:
            continue
        if event_id in rows:
            dup.add(event_id)
        rows[event_id] = {'eventId':event_id, 'home':home, 'away':away, 'kickoff':kickoff.isoformat(),
                          'homeScore':score[home], 'awayScore':score[away], 'providerUpdatedAt':updated.isoformat()}
    return [row for k,row in rows.items() if k not in dup]


def collect_finals(client, league):
    key = os.getenv('ODDS_API_KEY')
    if not key:
        raise ProviderError('Scores credential is not configured.')
    now = client.clock()
    from .odds_config import daily_credit_limit, monthly_credit_limit
    from .collection_control import controlled_odds, live_worker
    from .providers import request
    if client.transport is request and not live_worker():
        raise BudgetExceeded('Live collection is held.')
    ticket = client.store.reserve('odds', 2, daily_credit_limit(), monthly_credit_limit(), now)
    params = urlencode({'apiKey':key,'daysFrom':2,'dateFormat':'iso'})
    body, headers = controlled_odds(client, f'https://api.the-odds-api.com/v4/sports/{SPORTS[league]}/scores?{params}', f'{league}:scores', 2)
    try:
        cost = int({k.lower():v for k,v in headers.items()}.get('x-requests-last', '2'))
    except (ValueError, TypeError):
        cost = 2
    client.store.reconcile(ticket, cost)
    if cost > 2:
        raise BudgetExceeded('Unexpected score quota charge. Further collection stopped.')
    at = client.clock()
    try:
        finals = normalize_finals(json.loads(body), league, at)
    except (ValueError, TypeError):
        raise ProviderError('Scores response could not be parsed.') from None
    client.store.save('odds-finals', league, {'results': finals, 'sourceUrl':ODDS_SOURCE}, at)
    return client.store.latest('odds-finals', league)


def eligible_spreads(snap, now):
    if not snap:
        return {}
    at = timestamp(snap.get('ingestedAt'))
    if not at or at > now:
        return {}
    grouped = defaultdict(list)
    for q in active_quotes(snap, at).values():
        identity = event_identity(q)
        if not identity or q['market'] != 'Spread' or q['line'] % .5 != 0 or not at < identity[-1] <= at+CAPTURE_WINDOW:
            continue
        grouped[q['eventId']].append(q)
    # Provider event collisions or changed identities never reach research or settlement.
    return {event:rows for event,rows in grouped.items() if len({event_identity(q) for q in rows}) == 1}


def settle(offers, final):
    ident=event_identity(final)
    if not ident:
        return []
    out=[]
    for q in offers:
        if event_identity(q) != ident or q['selection'] not in (q['home'],q['away']):
            continue
        observed, updated = timestamp(q.get('capturedAt')), timestamp(final.get('providerUpdatedAt'))
        if not observed or not updated or not observed < ident[-1] < updated:
            continue
        margin=final['homeScore']-final['awayScore']
        adjusted=(margin if q['selection']==q['home'] else -margin)+q['line']
        out.append({**q, 'settlement':'cover' if adjusted>0 else 'loss' if adjusted<0 else 'push',
                    'homeScore':final['homeScore'],'awayScore':final['awayScore'],
                    'resultUpdatedAt':final['providerUpdatedAt'],'resultSourceUrl':ODDS_SOURCE})
    return out


def open_decisions(db, league, now):
    completed={x['data']['decisionKey'] for x in db.recent('agent-settlement',league,1024)}
    return [x['data'] for x in db.recent('agent-decision',league,1024) if
            x['data']['decisionKey'] not in completed and
            timedelta(0) < now-timestamp(x['data']['kickoff']) <= RESULT_WINDOW]


def recent_grades(db, league, now):
    """Retain exact settled decisions in the private view, independent of this run's writes."""
    decisions_by_id = {x['data']['decisionKey']: x['data'] for x in db.recent('agent-decision',league,1024)}
    archive=[]
    events=set()
    for saved in db.recent('agent-settlement',league,1024):
        result=saved['data']
        when=timestamp(saved['ingestedAt'])
        decision=decisions_by_id.get(result['decisionKey'])
        if not when or not timedelta(0)<=now-when<=timedelta(days=7) or not decision or not result.get('offers'):
            continue
        event=result['eventId']
        if decision['eventId']!=event or event in events:
            continue
        events.add(event)
        archive.append({**result,'decision':decision})
        if len(archive)>=30:
            break
    return archive


def decisions(client, league, snap, prior, nba=None, injury_reader=None, venues=None, only=None, persist=True, nba_schedule=None, college_notes=None):
    db, now = client.store, client.clock()
    result=[]
    already={row['eventId'] for row in saved_upcoming(db, league, now)} if persist else set()
    for event, rows in eligible_spreads(snap, now).items():
        if only is not None and event!=only:
            continue
        if event in already:
            continue
        q = rows[0]
        start=timestamp(q['kickoff'])
        if start<=now:
            continue
        evidence=[]
        if league=='nfl' and injury_reader:
            report=injury_reader.check(q)
            if report and 0 <= (client.clock()-timestamp(report['checkedAt'])).total_seconds() <= EVIDENCE_MAX_AGE.total_seconds():
                evidence += [dict(kind='availability', sourceUrl=NFL_INJURIES,
                    checkedAt=report['checkedAt'], position=r['position'], player=r['player'],
                    team=r['teamName'], status=r['status'], detail=f"{r['player']} ({r['team']}) · {r['status']}") for r in report['entries']]
        official=official_game(nba_schedule or [],q) if league=='nba' else None
        if official:
            start=min(start,timestamp(official['tip']))
            if official['status']!=1 or now>=start:
                continue
        if league=='nba' and nba:
            lookup={**q,'kickoff':official['tip']} if official else q
            evidence += [{**entry,'sourceUrl':entry['url'],
                          'scheduleUrl':f"https://www.nba.com/game/{official['gameId']}" if official else None}
                         for team in (q['away'],q['home'])
                         for entry in for_game(nba,lookup,client.clock(),team=team)][:8]
        if official:
            evidence.extend(back_to_back(nba_schedule,official,q))
        venue=(venues or {}).get(event)
        if league=='nfl' and venue:
            try:
                collect_weather(db,event,venue,client.clock(),client.transport)
            except (ProviderError, ValueError, OSError, KeyError):
                pass
        if league=='nfl':
            weather=db.latest('verified-context',f'nfl:{event}')
            if weather and weather['data']['teams']==[q['away'],q['home']] and timestamp(weather['data']['kickoff'])==start:
                evidence.extend({**e,'sourceUrl':e['url']} for e in weather['data']['entries']
                                if e['kind']=='weather' and timestamp(e['observedAt']) <= now < timestamp(e['validThrough']))
        # Same-book changes are observable data, never claimed to explain a move or predict a cover.
        moves=evidence_moves(snap,prior,event,q['home'])
        context_missing=[]
        for team in teams_without_availability({**q,'evidence':evidence}):
            context_missing.append(f'{team}: no verified player status shown.')
        if league=='nfl' and not any(row['kind']=='weather' for row in evidence):
            context_missing.append('No verified outdoor kickoff forecast for this matchup.')
        context_missing.append('No validated cover probability; no betting recommendation.')
        saved=[{k:x[k] for k in ('eventId','kickoff','home','away','bookKey','selection','line','odds','providerUpdatedAt')} |
               {'capturedAt':snap['ingestedAt']} for x in rows]
        row={'decisionKey':f"{snap['snapshotId']}:{event}",'eventId':event,
             'league':league,'home':q['home'],'away':q['away'],'kickoff':q['kickoff'],
             'savedAt':snap['ingestedAt'],'sourceUrl':ODDS_SOURCE,'verdict':'research','coverProbability':None,
             'officialTip':official['tip'] if official else None,'researchCutoff':start.isoformat(),'moves':moves,'evidence':evidence,'gaps':context_missing,'offers':saved}
        if league=='ncaab' and college_notes:
            note=college_notes.for_game(row)
            if note:
                row.update(note)
                start=min(start,timestamp(note['researchCutoff']))
        if league=='nba':
            row['basketballResearch']=nba_rotation(row, db.latest('nba-minutes', event) or db.latest('nba-minutes', league))
        if league=='ncaab':
            row['basketballResearch']=college_context(row, db.latest('ncaab-ratings', event) or db.latest('ncaab-ratings', league))
        if league in ('nba','ncaab'):
            from .schedule_feed import court
            site = court(db, row, timestamp(row['savedAt']))
            if site and (row['basketballResearch'].get('neutralSite') or {}).get('status') != 'verified':
                row['basketballResearch']['neutralSite'] = site
        row['nextCheck']=next_check(row)
        row['writeup']=narrative(row)
        row['reasoning']=grounded_brief(row)
        if client.clock() >= start:
            continue
        if persist:
            ensure_lifecycle(db, client.clock())
            shadow=freeze_shadow(db, row, client.clock())
            row['shadow']=shadow
            row['researchTrace']=run_pipeline(db, row, client.clock(), persist=True,
                                              champion=current_champion(db))
            row['researchStance']=row['researchTrace']['stance']
            db.save('agent-decision',league,row,client.clock())
            db.save('agent-next-check', league, {'decisionKey': row['decisionKey'], 'eventId': event,
                                                'nextCheck': row['nextCheck'], 'cutoff': start.isoformat()}, client.clock())
        else:
            row['researchTrace']=run_pipeline(db, row, client.clock(), persist=False)
            row['researchStance']=row['researchTrace']['stance']
        result.append(row)
    return result


def saved_upcoming(db, league, now):
    """A replay or failed refresh must not erase still-upcoming frozen research."""
    rows={}
    for item in db.recent('agent-decision',league,1024):
        row=item['data']
        saved=timestamp(row.get('savedAt'))
        start=timestamp(row.get('researchCutoff') or row.get('kickoff'))
        ingested = timestamp(item.get('ingestedAt'))
        if saved and ingested and start and saved <= ingested <= now < start <= saved+CAPTURE_WINDOW:
            rows.setdefault(row['eventId'],row)
    return list(rows.values())



def context_updates(db, now):
    """Read append-only supplements without substituting a later market price."""
    updates={}
    for item in db.recent('agent-college-context','ncaab',1024):
        body=item['data']
        observed=timestamp(item['ingestedAt'])
        checked=timestamp(body.get('collegeSourceCheckedAt'))
        if observed and checked and checked<=observed<=now:
            updates.setdefault(body['decisionKey'],body)
    return updates


def apply_college_context(row, update):
    if not update or row.get('collegeNote'):
        return row
    saved=timestamp(row.get('savedAt'))
    cutoff=timestamp(row.get('researchCutoff') or row.get('kickoff'))
    observed=timestamp(update.get('collegeSourceCheckedAt'))
    official_tip=timestamp(update.get('researchCutoff'))
    if (row['decisionKey']!=update.get('decisionKey') or row['eventId']!=update.get('eventId') or
        (row['home'],row['away'])!=(update.get('home'),update.get('away')) or
        not all((saved,cutoff,observed,official_tip)) or not saved<=observed<min(cutoff,official_tip) or
        not update.get('collegeNote')):
        return row
    return {**row,'researchCutoff':min(cutoff,official_tip).isoformat(),
            'collegeSourceCheckedAt':update['collegeSourceCheckedAt'],'collegeDiscovery':update['collegeDiscovery'],
            'collegeNote':update['collegeNote'],'collegeContextAddedLater':True}


def enrich_saved_college(client, visible, reader):
    db=client.store
    updates=context_updates(db,client.clock())
    out=[]
    for row in visible:
        composed=apply_college_context(row,updates.get(row['decisionKey']))
        if not composed.get('collegeNote') and reader and not row.get('collegeNote'):
            note=reader.for_game(row)
            if note:
                update={**note,**{key:row[key] for key in ('decisionKey','eventId','home','away')}}
                composed=apply_college_context(row,update)
                checked=client.clock()
                cutoff=timestamp(composed['researchCutoff'])
                observed=timestamp(note['collegeSourceCheckedAt'])
                if composed is not row and observed<=checked<cutoff:
                    db.save('agent-college-context','ncaab',update,checked)
                    updates[row['decisionKey']]=update
                elif not observed or observed>checked:
                    composed=row
        if client.clock()<timestamp(composed.get('researchCutoff') or composed['kickoff']):
            out.append(composed)
    return out,updates



def _league_events(client, league, current, checks):
    try:
        return client.events(league)
    except (ProviderError, ValueError, OSError, AttributeError):
        events = ((current or {}).get('data') or {}).get('quotes') or []
        checks[league] = 'schedule_unavailable'
        return events


def _refresh_league_odds(client, league, current, checks, prepared=None):
    from .poll_plan import league_poll_plan
    now = client.clock()
    if prepared is None:
        events = _league_events(client, league, current, checks)
        plan = league_poll_plan(now, [q.get('kickoff') for q in events], (current or {}).get('ingestedAt'))
    else:
        events, plan = prepared
    last_close = client.store.latest('odds', f'{league}:close')
    closing = plan['kind'] == 'closing'
    captured = timestamp((last_close or {}).get('ingestedAt'))
    if plan['skip'] or (closing and captured and (now - captured).total_seconds() < plan['ttl']):
        checks.setdefault(league, plan['reason'] if plan['skip'] else 'fresh_snapshot')
        return current
    pulled = client.odds(league, plan['markets'], ttl=plan['ttl'], closing=closing)
    result = client.store.latest('odds', f'{league}:spreads') or pulled
    checks.setdefault(league, _scan_check(events, result, now, client.clock()))
    return result


def _scan_check(events, snapshot, requested, finished):
    from .poll_plan import PREGAME_WINDOW
    at = timestamp((snapshot or {}).get('ingestedAt'))
    if not at or not requested <= at <= finished or snapshot['data'].get('sample'):
        return 'no_new_scan'
    # A successful response can contain only stale prices or unrelated games.
    # Only require spreads when the schedule contains an identifiable near start.
    due = {key for row in events if (key := event_identity(row))
           and at < key[-1] <= requested + PREGAME_WINDOW}
    if due and not any(event_identity(q) in due for offers in eligible_spreads(snapshot, at).values()
                       for q in offers):
        return 'no_current_pregame_spread'
    return 'refreshed'


def coverage_receipt(snapshot, rows, now, refresh_failed=False, *, web_events=()):
    """A feed receipt, not evidence scoring; collection and freshness are independent."""
    captured=timestamp((snapshot or {}).get('ingestedAt'))
    has_snapshot=bool(captured and captured<=now)
    matches=len(rows)
    verified = linked = market_only = 0
    for row in rows:
        context = bool(row.get('collegeNote') or any(
            e.get('kind') in ('availability','rest','venue','weather') for e in row.get('evidence', [])))
        web = row.get('eventId') in web_events or bool((row.get('brief') or {}).get('web'))
        verified += context
        linked += web
        market_only += not (context or web)
    return {'marketSnapshotStatus': 'refresh_failed' if refresh_failed else 'saved' if has_snapshot else 'not_collected',
            'marketSnapshotAt':captured.isoformat() if has_snapshot else None,
            'upcomingBriefs':matches,'withVerifiedContext':verified,'withLinkedResearch':linked,'marketOnly':market_only}


class CycleBudgetExceeded(BudgetExceeded):
    """Local odds limits cannot cover the next cycle before any paid call."""


def run(client, collect=False, venues=None, college_official_notes=False, include_context=True, *, locked=False, after_scans=None):
    db, at = client.store, client.clock()
    report={'startedAt':at.isoformat(),'mode':'live' if collect else 'saved_replay',
            'recommendationsEnabled':False,'leagues':{}}
    notes=OfficialNotes(client.clock,client.transport) if college_official_notes else None
    before=db.usage('odds',at)['monthlyReservedCredits']
    with (nullcontext() if locked else db.exclusive('agent')):
        pending={league:open_decisions(db,league,at) for league in LEAGUES}
        from .odds_config import daily_credit_limit, monthly_credit_limit, odds_credit_cost
        from .settlement_review import plan_settlements
        plans = {name: plan_settlements(db, name, rows, at) for name, rows in pending.items()}
        score_due = set()
        for name, rows in pending.items():
            # Do not poll a two-day result feed every half hour while games
            # are still playing, or repeatedly for a missing historical result.
            last = timestamp((db.latest('odds-finals', name) or {}).get('ingestedAt'))
            if last and at - last < timedelta(hours=2):
                continue
            wait = timedelta(hours=3 if name == 'nfl' else 2)
            if any(plans[name][row['decisionKey']]['reason'] == 'missing_final'
                   and at - timestamp(row['kickoff']) >= wait for row in rows):
                score_due.add(name)
        prefetched, checks, prepared = {}, {}, {}
        if collect:
            remaining = available_credits(client)
            caps = db.usage('odds', at)
            if os.getenv('JUJU_STAGING_ODDS_PILOT') == '1':
                from .poll_plan import allocate_scans
                latest = {name: db.latest('odds', f'{name}:spreads') for name in LEAGUES}
                events = {name: _league_events(client, name, latest[name], checks) for name in LEAGUES}
                room = min(daily_credit_limit() - caps['dailyReservedCredits'], monthly_credit_limit() - before)
                if remaining < 2:
                    raise BudgetExceeded('Provider credits insufficient for a spread scan.')
                allocation, score_due = allocate_scans(client.clock(), events, latest, score_due,
                                                       min(room,remaining),daily_credit_limit(),caps['dailyReservedCredits'])
                if not score_due and all(p['skip'] for p in allocation.values()) and (
                        room < 2 or any(p.get('reason') == 'budget_deferred' for p in allocation.values())):
                    raise CycleBudgetExceeded('Odds budget reserved for upcoming pregame windows.')
                prepared = {name:(events[name], allocation[name]) for name in allocation}
            else:
                budget=odds_credit_cost('all')*len(LEAGUES)+2*len(score_due)
                if remaining < budget:
                    raise BudgetExceeded('Provider credits insufficient for the bounded daily cycle.')
                if (caps['dailyReservedCredits']+budget>daily_credit_limit() or
                    before+budget>monthly_credit_limit()):
                    raise CycleBudgetExceeded('Juju budget cannot accommodate this daily cycle.')
            def pull(league):
                older=db.recent('odds',f'{league}:spreads',1)
                current=older[0] if older else None
                try:
                    return league, _refresh_league_odds(client, league, current, checks, prepared.get(league)), None
                except ProviderError as exc:
                    return league, None, exc
            # Shared quota reconciliation serializes paid provider traffic.
            def urgent(name):
                return name in prepared and prepared[name][1]['kind'] == 'validation'
            order = sorted(prepared or LEAGUES, key=lambda name: not urgent(name))
            due = []
            for league in order:
                # Capture all due leagues before grading any of them. Do not
                # wait for unrelated full-board or closing calls to finish.
                if due and not urgent(league):
                    after_scans(tuple(due))
                    due.clear()
                league, snap, error = pull(league)
                prefetched[league]=(snap, error)
                if after_scans and urgent(league) and league in ('nba','ncaab') and snap and not error:
                    due.append(league)
            if due:
                after_scans(tuple(due))
        for league in LEAGUES:
            warnings=[]
            odds_refresh_failed=False
            older=db.recent('odds',f'{league}:spreads',2)
            snap=older[0] if older else None
            prior=older[1] if len(older)>1 else None
            if collect:
                snap, error = prefetched.get(league, (snap, None))
                if error:
                    # Never present a failed fetch as a quiet market or freeze a new decision.
                    # BudgetExceeded is deliberately not caught.
                    snap=db.latest('odds', f'{league}:spreads')
                    odds_refresh_failed=True
                    warnings.append('Could not refresh spreads. Any briefs below use earlier saved offers.')
                if snap and older and snap.get('snapshotId')!=older[0]['snapshotId']:
                    prior=older[0]
            nba=None
            schedule=[]
            if league=='nba':
                if collect and include_context:
                    try:
                        nba=collect_report(db,client.clock(),client.transport)
                    except (ProviderError, ValueError, OSError):
                        pass
                    if snap:
                        dates=sorted({timestamp(quotes[0]['kickoff']).astimezone(ET).date()
                                      for quotes in eligible_spreads(snap,client.clock()).values()})
                        if dates:
                            dates=[*dates[:2],dates[0]-timedelta(days=1)]
                        for game_date in dates:
                            day=game_date.isoformat()
                            try:
                                schedule.extend(collect_schedule(db,day,client.clock(),client.transport))
                            except (ProviderError, ValueError, OSError):
                                continue
                else:
                    item=db.latest('nba-official','injuries')
                    nba=item['data'] if item else None
            same={x['data']['decisionKey'] for x in db.recent('agent-decision',league,1024)}
            # Never backdate or duplicate a saved scan. Replay is only for still-upcoming matchups.
            if snap and eligible_spreads(snap, client.clock()).keys() - {k.split(':', 1)[1] for k in same if k.startswith(f"{snap['snapshotId']}:")}:
                decisions(client,league,snap,prior,nba,
                    InjuryReader(client.clock,client.transport) if collect and include_context and league=='nfl' else None,
                    venues if collect and include_context else None,nba_schedule=schedule,college_notes=notes if include_context else None)
            visible=saved_upcoming(db,league,client.clock())
            college_updates={}
            if league=='ncaab':
                visible,college_updates=enrich_saved_college(client,visible,notes)
            plan = plans[league]
            if collect and league in score_due:
                try:
                    collect_finals(client, league)
                    plan = plan_settlements(db, league, pending[league], client.clock())
                except ProviderError:
                    warnings.append('Could not refresh scores. Unverified results remain pending.')
            closed=[]
            for row in pending[league]:
                entry = plan[row['decisionKey']]
                if entry.get('grades'):
                    settled = {'decisionKey':row['decisionKey'], 'eventId':row['eventId'],
                               'finalSnapshotId':entry['finalSnapshotId'], 'offers':entry['grades']}
                    # Shifted starts cannot establish a reliable closing quote.
                    if not entry.get('reconciliation'):
                        settled = attach_settlement_clv(db, league, row, settled, client.clock())
                    db.save('agent-settlement',league,settled,client.clock())
                    closed.append(settled)
            grades=recent_grades(db,league,client.clock())
            for grade in grades:
                settled_decision=grade['decision']
                enriched=apply_college_context(settled_decision,college_updates.get(grade['decisionKey']))
                if enriched is not settled_decision:
                    grade['laterCollegeContext']=enriched
            report_at=client.clock()
            last_scan=snap or (older[0] if older else None)
            report['leagues'][league]={'decisions':visible,'settlements':closed,
                'coverage':{**coverage_receipt(last_scan,visible,report_at,odds_refresh_failed),
                            'refreshCheck': 'refresh_failed' if odds_refresh_failed else checks.get(league, 'unchecked')},
                'upcoming':upcoming(last_scan,report_at),
                'warnings':warnings,'recentGrades':grades,'stillPending':len(pending[league])-len(closed)}
    report['collegeOfficialNotesStatus']=notes.status if notes else 'disabled'
    report['oddsCreditsReserved']=db.usage('odds',client.clock())['monthlyReservedCredits']-before
    return report


def render(report):
    def safe(v):
        return escape(str(v), quote=True)

    def source(url):
        parsed=urlsplit(url or '')
        return f' <a href="{safe(url)}">Source</a>' if parsed.scheme=='https' and parsed.hostname else ''

    parts=['''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Juju · Automated research pilot</title>
<style>html{color-scheme:dark}body{margin:0;background:#111210;color:#f4f4ee;font:16px/1.55 system-ui,sans-serif}main{max-width:540px;margin:auto;padding:20px}a{color:#d8f1aa}time,small,p{color:#c5c8bf}h1,h2,h3{font-weight:600;line-height:1.18}h1{letter-spacing:-.045em}section{margin-top:26px}details{padding:10px 0;border-top:1px solid #353830}summary{cursor:pointer;min-height:32px}ul{padding-left:20px}li{margin:5px 0}.tag{color:#d8f1aa}</style>
<main><a href="/">Juju</a><h1>Automated research pilot</h1>''']
    mode={'live':'New provider scan','saved_replay':'Replay of saved provider data','source_check':'Saved lines and a new source check'}[report['mode']]
    parts.append(f'<p>{mode} · <time>{safe(report["startedAt"])}</time></p><p>Generated by Juju from the records it could verify. Private research, not live odds or picks.</p>')
    for league, title in [('nfl','NFL'),('nba','NBA'),('ncaab','Men’s college basketball')]:
        group=report['leagues'][league]
        parts.append(f'<section><h2>{title}</h2><p>{len(group["decisions"])} new matchup briefs · {len(group["settlements"])} graded · {group["stillPending"]} awaiting a verified result</p>')
        for row in group['decisions']:
            parts.append(f'<details><summary>{safe(row["away"])} at {safe(row["home"])} · <span class="tag">Pass</span></summary>')
            parts.append(f'<p>No proven edge. Quotes saved <time>{safe(row["savedAt"])}</time>.{source(row["sourceUrl"])}</p><ul>')
            for offer in row['offers'][:6]:
                parts.append(f'<li>{safe(offer["selection"])} {offer["line"]:+g} ({offer["odds"]:+d}) · {safe(offer["bookKey"])}</li>')
            parts.append('</ul>')
            for block in row['writeup']:
                parts.append(f'<h3>{safe(block["title"])}</h3><p>{safe(block["text"])}'+''.join(source(u) for u in block['sources'])+'</p>')
            parts.append('</details>')
        for match in group['settlements']:
            outcomes=match['offers']
            line=outcomes[0]
            parts.append(f'<details><summary>Final: {safe(line["away"])} {line["awayScore"]}, {safe(line["home"])} {line["homeScore"]}</summary><ul>')
            for q in outcomes:
                parts.append(f'<li>{safe(q["selection"])} {q["line"]:+g} · {safe(q["bookKey"])} · {safe(q["settlement"])}</li>')
            parts.append(f'</ul><p>Verified final.{source(line["resultSourceUrl"])}</p></details>')
        parts.append('</section>')
    return '\n'.join(parts)+"</main></html>"


def writeup_event(client,event,venues=None):
    now=client.clock()
    scans=[s for s in client.store.recent('odds','nfl:spreads',100) if event in eligible_spreads(s,now)]
    if not scans:
        raise ValueError('No verified pregame offers for that event.')
    current=scans[0]
    at=timestamp(current['ingestedAt'])
    older=[s for s in scans[1:] if timedelta(0)<at-timestamp(s['ingestedAt'])<=timedelta(hours=24)]
    comparison=older[-1] if older else None
    rows=decisions(client,'nfl',current,comparison,injury_reader=InjuryReader(client.clock,client.transport),
                   venues=venues,only=event,persist=False)
    if not rows:
        raise ValueError('No new pregame write-up was made.')
    blank={'decisions':[],'settlements':[],'stillPending':0}
    return {'startedAt':now.isoformat(),'mode':'source_check','recommendationsEnabled':False,'oddsCreditsReserved':0,
            'leagues':{**dict.fromkeys(LEAGUES,blank),'nfl':{**blank,'decisions':rows}}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True,type=Path)
    parser.add_argument('--collect',action='store_true',help='Spend at most 9 credits through the existing budget gates.')
    parser.add_argument('--venues',type=Path,help='Optional reviewed NFL event-to-venue map; cannot override event identity.')
    parser.add_argument('--html',type=Path,help='Write a private, static pilot briefing.')
    parser.add_argument('--college-official-notes',action='store_true',help='Enable bounded first-party notes discovery in the worker. No AI or additional odds calls.')
    parser.add_argument('--writeup-event',help='NFL-only; live public context plus saved odds, no odds credits.')
    args=parser.parse_args()
    os.umask(0o077)
    try:
        venue=json.loads(args.venues.read_text()) if args.venues else None
        client=Providers(Store(args.db))
        if args.collect and args.writeup_event:
            parser.error('--collect and --writeup-event are separate modes.')
        result=writeup_event(client,args.writeup_event,venue) if args.writeup_event else run(client,args.collect,venue,args.college_official_notes)
        if args.html:
            temp=args.html.with_suffix('.tmp')
            temp.write_text(render(result),encoding='utf-8')
            temp.replace(args.html)
        print(json.dumps(result,allow_nan=False))
    except (ProviderError, BudgetExceeded, ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None


if __name__=='__main__':
    main()
