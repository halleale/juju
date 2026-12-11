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
        def odds(league, scope):
            if league=='nfl':
                raise ProviderError('Limit test')
            return self.store.latest('odds',league+':'+scope)
        self.client.odds=odds
        self.client.transport=lambda *_: (_ for _ in ()).throw(ProviderError('Source not loaded'))
        with patch('backend.agent_cycle.available_credits',return_value=20):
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
            return {'data':{'results':normalize_finals([self.final(league)],league,self.now)}}
        with patch('backend.agent_cycle.available_credits',return_value=20), patch('backend.agent_cycle.collect_finals',side_effect=scores):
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
