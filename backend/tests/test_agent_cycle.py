from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.agent_cycle import normalize_finals, run
from backend.providers import ProviderError, Providers, SPORTS
from backend.store import Store


class AgentCycleTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'test.sqlite')
        self.start=datetime(2026,12,10,20,tzinfo=timezone.utc)
        self.now=self.start-timedelta(hours=1)
        self.client=Providers(self.store, lambda *a: self.fail('Offline cycle accessed network'),lambda: self.now)

    def quotes(self,league):
        q=dict(eventId=league+'-game', home='Home',away='Away',league=league,
            kickoff=self.start.isoformat(), market='Spread', bookKey='draftkings',
            providerUpdatedAt=(self.now-timedelta(seconds=10)).isoformat(), timestampScope='market')
        return [dict(q,selection='Home',line=-4,odds=-110),dict(q,selection='Away',line=4,odds=-110)]

    def final(self,league, **replace):
        return dict(dict(id=league+'-game',sport_key=SPORTS[league],home_team='Home',away_team='Away',
            commence_time=self.start.isoformat(),last_update=(self.start+timedelta(hours=3)).isoformat(),
            completed=True,scores=[{'name':'Home','score':'24'},{'name':'Away','score':'20'}]),**replace)

    def test_three_league_lap_is_idempotent_and_settles_pushes(self):
        for league in ('nfl','nba','ncaab'):
            self.store.save('odds',league+':spreads',{'quotes':self.quotes(league)},self.now)
        first=run(self.client)
        self.assertFalse(first['recommendationsEnabled'])
        self.assertEqual(first['oddsCreditsReserved'],0)
        for rows in first['leagues'].values():
            self.assertEqual(len(rows['decisions']),1)
            self.assertIsNone(rows['decisions'][0]['coverProbability'])
        self.now=self.start+timedelta(hours=4)
        for league in ('nfl','nba','ncaab'):
            finals=normalize_finals([self.final(league)],league,self.now)
            self.store.save('odds-finals',league,{'results':finals},self.now)
        second=run(self.client)
        for rows in second['leagues'].values():
            self.assertFalse(rows['decisions'])
            self.assertEqual([q['settlement'] for q in rows['settlements'][0]['offers']],['push','push'])
        third=run(self.client)
        self.assertTrue(all(not v['settlements'] for v in third['leagues'].values()))
        for league,rows in third['leagues'].items():
            result=rows['recentGrades'][0]
            decision=first['leagues'][league]['decisions'][0]
            self.assertEqual(result['decisionKey'],decision['decisionKey'])
            self.assertEqual(result['decision'],decision)
            self.assertEqual(len(self.store.recent('agent-settlement',league)),1)
        from backend.agent_slate import render
        self.assertIn('Saved pregame reasoning',render(third))
        self.assertIn('Home -4 (-110) · DraftKings · <strong>push</strong>',render(third))

    def test_failed_spread_refresh_retains_original_brief_and_other_leagues(self):
        from unittest.mock import patch
        for league in SPORTS.keys() & {'nfl','nba','ncaab'}:
            self.store.save('odds',league+':spreads',{'quotes':self.quotes(league)},self.now)
        first=run(self.client)
        self.assertEqual(run(self.client)['leagues']['nfl']['decisions'],first['leagues']['nfl']['decisions'])
        self.now=self.now+timedelta(minutes=20)
        def odds(league, scope, **_kwargs):
            if league=='nfl':
                raise ProviderError('Limit test')
            return self.store.latest('odds',league+':'+scope)
        self.client.odds=odds
        self.client.events=lambda league: [{'kickoff': q['kickoff']} for q in self.quotes(league)]
        self.client.transport=lambda *_: (_ for _ in ()).throw(ProviderError('Source not loaded'))
        with patch('backend.agent_cycle.available_credits',return_value=200):
            report=run(self.client,collect=True)
        self.assertEqual(report['leagues']['nfl']['decisions'],first['leagues']['nfl']['decisions'])
        self.assertEqual(len(self.store.recent('agent-decision','nfl')),1)
        self.assertTrue(report['leagues']['nfl']['warnings'])
        self.assertTrue(report['leagues']['ncaab']['decisions'])
        from backend.agent_slate import render
        self.assertIn('Could not refresh spreads',render(report))

    def test_failed_score_request_keeps_pending_and_other_leagues_can_grade(self):
        from unittest.mock import patch
        for league in ('nfl','ncaab'):
            self.store.save('odds',league+':spreads',{'quotes':self.quotes(league)},self.now)
        run(self.client)
        self.now=self.start+timedelta(hours=4)
        self.client.odds=lambda *args: None
        self.client.transport=lambda *_: (_ for _ in ()).throw(ProviderError('Source not loaded'))
        def scores(client,league):
            if league=='nfl':
                raise ProviderError('Timed out')
            self.store.save('odds-finals', league, {'results':normalize_finals([self.final(league)],league,self.now)}, self.now)
            return self.store.latest('odds-finals', league)
        with patch('backend.agent_cycle.available_credits',return_value=200), patch('backend.agent_cycle.collect_finals',side_effect=scores):
            report=run(self.client,collect=True)
        self.assertIn('Unverified results remain pending.',report['leagues']['nfl']['warnings'][0])
        self.assertEqual(report['leagues']['nfl']['stillPending'],1)
        self.assertEqual(len(report['leagues']['ncaab']['recentGrades']),1)

    def test_in_progress_duplicates_and_future_updates_are_rejected(self):
        self.now=self.start+timedelta(hours=4)
        final=self.final('nfl')
        self.assertEqual(normalize_finals([final,final],'nfl',self.now),[])
        self.assertEqual(normalize_finals([self.final('nfl',completed=False)],'nfl',self.now),[])
        future=(self.now+timedelta(seconds=1)).isoformat()
        self.assertEqual(normalize_finals([self.final('nfl',last_update=future)],'nfl',self.now),[])

    def test_mismatched_tip_cannot_grade_a_frozen_offer(self):
        self.store.save('odds','nfl:spreads',{'quotes':self.quotes('nfl')},self.now)
        run(self.client)
        self.now=self.start+timedelta(hours=4)
        late=(self.start+timedelta(minutes=10)).isoformat()
        final=normalize_finals([self.final('nfl',commence_time=late)],'nfl',self.now)
        self.store.save('odds-finals','nfl',{'results':final},self.now)
        self.assertEqual(run(self.client)['leagues']['nfl']['stillPending'],1)

    def test_writeup_explains_price_tradeoff_without_claiming_an_edge(self):
        from backend.agent_writeup import narrative
        report=narrative(dict(league='nfl',home='Home',away='Away',sourceUrl='https://example.com',
            moves=[],evidence=[],offers=[dict(selection='Home',bookKey='draftkings',line=4.5,odds=100),
                dict(selection='Home',bookKey='betmgm',line=5,odds=-105)]))
        text=' '.join(x['text'] for x in report)
        self.assertIn('A 5-point loss loses at +4.5 and pushes at +5',text)
        self.assertIn('lower payout',text)
        self.assertIn('Without a tested cover forecast',text)

    def test_pregame_college_supplement_does_not_mutate_the_frozen_offer(self):
        from unittest.mock import patch
        src='https://example.com/official'
        self.store.save('odds','ncaab:spreads',{'quotes':self.quotes('ncaab')},self.now)
        original=run(self.client)['leagues']['ncaab']['decisions'][0]
        self.now+=timedelta(minutes=20)
        note=dict(researchCutoff=self.start.isoformat(),collegeSourceCheckedAt=self.now.isoformat(),
                  collegeDiscovery=src,collegeNote=[dict(title='Sourced case',text='Evidence.',sources=[src])])
        with patch('backend.agent_cycle.OfficialNotes') as reader:
            reader.return_value.status='verified'
            reader.return_value.for_game.return_value=note
            enriched=run(self.client,college_official_notes=True)['leagues']['ncaab']['decisions'][0]
            self.assertEqual(reader.return_value.for_game.call_count,1)
            self.assertEqual(run(self.client,college_official_notes=True)['leagues']['ncaab']['decisions'][0],enriched)
            self.assertEqual(reader.return_value.for_game.call_count,1)
        self.assertTrue(enriched['collegeContextAddedLater'])
        self.assertEqual(enriched['offers'],original['offers'])
        self.assertEqual(enriched['decisionKey'],original['decisionKey'])
        self.assertEqual(enriched,run(self.client)['leagues']['ncaab']['decisions'][0])
        self.assertEqual(self.store.latest('agent-decision','ncaab')['data'],original)
        self.assertEqual(len(self.store.recent('agent-college-context','ncaab')),1)
        self.now=self.start+timedelta(hours=4)
        finals=normalize_finals([self.final('ncaab')],'ncaab',self.now)
        self.store.save('odds-finals','ncaab',{'results':finals},self.now)
        result=run(self.client)['leagues']['ncaab']['recentGrades'][0]
        self.assertEqual(result['decision'],original)
        self.assertEqual(result['laterCollegeContext']['offers'],original['offers'])
        from backend.agent_slate import render
        self.assertIn('Research added before tip',render(run(self.client)))

    def test_pregame_college_supplement_rejects_mismatched_and_post_tip_context(self):
        from backend.agent_cycle import apply_college_context
        self.store.save('odds','ncaab:spreads',{'quotes':self.quotes('ncaab')},self.now)
        row=run(self.client)['leagues']['ncaab']['decisions'][0]
        update={k:row[k] for k in ('home','away','decisionKey','eventId','researchCutoff')}
        update.update(collegeSourceCheckedAt=self.now.isoformat(),collegeDiscovery='https://example.com',
                      collegeNote=[{'title':'Sourced case'}])
        self.assertIsNot(apply_college_context(row,update),row)
        for bad in (dict(away='Wrong team'),dict(decisionKey='Wrong quote'),
                    dict(collegeSourceCheckedAt=self.start.isoformat()),
                    dict(researchCutoff=self.now.isoformat())):
            self.assertIs(apply_college_context(row,{**update,**bad}),row)

    def test_due_spread_check_detects_stale_unrelated_and_reused_results(self):
        from backend.agent_cycle import _scan_check, _refresh_league_odds
        events = self.quotes('nba')
        def check(rows, at=None):
            snap = {'ingestedAt':(at or self.now).isoformat(),'data':{'quotes':rows}}
            return _scan_check(events, snap, self.now, self.now)
        self.assertEqual(check(events), 'refreshed')
        self.assertEqual(check(events, self.now-timedelta(seconds=1)), 'no_new_scan')
        self.assertEqual(check([]), 'no_current_pregame_spread')
        self.assertEqual(check(self.quotes('nfl')), 'no_current_pregame_spread')
        stale = (self.now-timedelta(minutes=15)).isoformat()
        self.assertEqual(check([dict(q,providerUpdatedAt=stale) for q in events]), 'no_current_pregame_spread')
        checks = {}
        self.client.events = lambda _: []
        _refresh_league_odds(self.client,'nba',None,checks)
        self.assertEqual(checks['nba'], 'no_upcoming_games')
        self.client.events = lambda _: events
        checks = {}
        _refresh_league_odds(self.client,'nba',{'ingestedAt':self.now.isoformat()},checks)
        self.assertEqual(checks['nba'], 'fresh_snapshot')

    def test_coverage_receipt_separates_source_gaps_from_market_failure(self):
        from backend.agent_cycle import coverage_receipt
        from backend.agent_slate import coverage_caption
        snapshot={'ingestedAt':self.now.isoformat()}
        ok=coverage_receipt(snapshot,[{'collegeNote':[{'title':'note'}]},{}],self.now)
        self.assertEqual((ok['upcomingBriefs'],ok['withVerifiedContext'],ok['marketOnly']),(2,1,1))
        self.assertIn('1 of 2 saved briefs had verified context',coverage_caption({'coverage':ok}))
        failed=coverage_receipt(snapshot,[{}],self.now,True)
        self.assertEqual(failed['marketSnapshotAt'],self.now.isoformat())
        self.assertIn('Market refresh failed',coverage_caption({'coverage':failed}))
        missing=coverage_receipt(None,[],self.now)
        self.assertIn('No saved market scan',coverage_caption({'coverage':missing}))

    def test_first_recovered_cron_records_gap_without_rewriting_history(self):
        from backend.worker import cycle
        prior = self.now - timedelta(minutes=104)
        self.store.save('scheduler-receipt','worker',dict(executionMode='cron',startedAt=prior.isoformat()),prior)
        result = cycle(self.client,research=False,interval_seconds=1800,execution_mode='cron')
        self.assertEqual(result.get('previousStartGapSeconds'),6240)
        self.assertIn('cron_gap',[a['kind'] for a in result['alerts']])
        self.now += timedelta(minutes=30)
        again = cycle(self.client,research=False,interval_seconds=1800,execution_mode='cron')
        self.assertNotIn('previousStartGapSeconds',again)

    def test_due_scans_register_before_nonurgent_calls(self):
        from unittest.mock import patch
        import os
        self.now = self.start - timedelta(minutes=65)
        self.client.events = self.quotes
        calls = []
        def odds(league, scope, **kwargs):
            calls.append(league)
            self.store.save('odds',league+':spreads',{'quotes':self.quotes(league)},self.now)
            return self.store.latest('odds',league+':spreads')
        self.client.odds = odds
        plans = {name:dict(kind='validation' if name!='nfl' else 'full',skip=False,markets='spreads',ttl=0)
                 for name in ('nfl','nba','ncaab')}
        with patch.dict(os.environ,{'JUJU_STAGING_ODDS_PILOT':'1'}), \
                patch('backend.agent_cycle.available_credits',return_value=15000), \
                patch('backend.poll_plan.allocate_scans',return_value=(plans,set())):
            run(self.client,collect=True,include_context=False,after_scans=calls.append)
        self.assertEqual(calls,['nba','ncaab',('nba','ncaab'),'nfl'])

    def test_pilot_low_budget_still_captures_cutoff_spreads(self):
        from unittest.mock import patch
        import os
        self.now = self.start - timedelta(minutes=65)
        self.store.reserve('odds',238,240,19000,self.now)
        self.client.events=lambda league: self.quotes(league) if league=='nba' else []
        calls=[]
        def odds(league,scope,**kwargs):
            calls.append((league,scope,kwargs))
            self.store.reserve('odds',2,240,19000,self.now)
            self.store.save('odds','nba:spreads',{'quotes':self.quotes('nba')},self.now)
            return self.store.latest('odds','nba:spreads')
        self.client.odds=odds
        from backend.agent_cycle import CycleBudgetExceeded
        with patch.dict(os.environ,{'JUJU_STAGING_ODDS_PILOT':'1','ODDS_DAILY_CREDIT_LIMIT':'240'}), \
                patch('backend.agent_cycle.available_credits',return_value=15000):
            frozen = []
            def after_scans(leagues):
                frozen.append((leagues, bool(self.store.latest('odds','nba:spreads')),
                               bool(self.store.latest('agent-decision','nba'))))
            report=run(self.client,collect=True,include_context=False,after_scans=after_scans)
            self.assertEqual(frozen,[(('nba',),True,False)])
            self.assertEqual(calls,[('nba','spreads',dict(ttl=0,closing=False))])
            self.assertEqual(report['oddsCreditsReserved'],2)
            self.assertEqual(len(report['leagues']['nba']['decisions']),1)
            with self.assertRaises(CycleBudgetExceeded):
                run(self.client,collect=True,include_context=False)
            self.assertEqual(len(calls),1)

    def test_no_score_polls_while_playing_or_after_recent_check(self):
        from unittest.mock import patch
        self.store.save('odds','nba:spreads',{'quotes':self.quotes('nba')},self.now)
        run(self.client)
        self.client.events=lambda _: []
        with patch('backend.agent_cycle.available_credits',return_value=200), \
             patch('backend.agent_cycle.collect_finals') as scores:
            self.now=self.start+timedelta(minutes=85)
            run(self.client,collect=True,include_context=False)
            scores.assert_not_called()
            self.now=self.start+timedelta(hours=3)
            self.store.save('odds-finals','nba',dict(results=[]),self.now-timedelta(minutes=90))
            run(self.client,collect=True,include_context=False)
            scores.assert_not_called()
            self.now+=timedelta(minutes=31)
            run(self.client,collect=True,include_context=False)
            scores.assert_called_once_with(self.client,'nba')

    def test_pacing_reserves_future_windows_and_honors_actual_room(self):
        from backend.poll_plan import allocate_scans
        from backend.odds_config import odds_credit_cost
        events={'nba':[{'kickoff':(self.now+timedelta(minutes=m)).isoformat()} for m in [5,65,65]],
                'ncaab':[{'kickoff':(self.now+timedelta(minutes=95)).isoformat()}]}
        plans,scores=allocate_scans(self.now,events,{},['nba'],4,240,200)
        self.assertEqual(plans['nba']['markets'],'spreads')
        self.assertEqual(plans['ncaab']['reason'],'budget_deferred')
        self.assertFalse(scores)
        for room in range(0,30):
            plans,scores=allocate_scans(self.now,events,{},['nfl','nba'],room,240,160)
            cost=sum(odds_credit_cost(p['markets']) for p in plans.values() if not p['skip'])
            self.assertLessEqual(cost+2*len(scores),room)

    def test_preserves_credit_for_larger_window_before_utc_reset(self):
        from backend.poll_plan import allocate_scans
        now=datetime(2026,12,10,23,26,tzinfo=timezone.utc)
        games={'nba':[dict(eventId='a',kickoff=(now+timedelta(minutes=64)).isoformat())],
               'ncaab':[dict(eventId=str(i),kickoff=(now+timedelta(minutes=94)).isoformat())
                        for i in range(15)]}
        plans,scores=allocate_scans(now,games,{},['nba'],2,240,238)
        self.assertTrue(all(p['skip'] for p in plans.values()))
        self.assertFalse(scores)
        plans,scores=allocate_scans(now+timedelta(minutes=30),games,{},['nba'],2,240,238)
        self.assertEqual(plans['ncaab']['markets'],'spreads')
        self.assertFalse(scores)
