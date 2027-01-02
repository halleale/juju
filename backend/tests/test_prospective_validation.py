from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
import json

from backend.providers import Providers
from backend.store import Store, ResearchBusy
from backend.validation import register_due, grade_due, report
from backend.worker import cycle
from backend.shadow_cycle import in_cutoff
from backend.web_research import refresh_slate_research, research_game
from backend.research_view import ops_health


class ProspectiveTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'test.sqlite')
        self.now = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(minutes=70)
        self.row = dict(league='ncaab', eventId='game', decisionKey='early:k',
                        home='Home', away='Away', kickoff=self.tip.isoformat(),
                        savedAt=(self.now-timedelta(hours=2)).isoformat(),
                        basketballResearch={'neutralSite': {'status':'verified', 'site':'home',
                              'sourceUrl':'https://example.com/venue',
                              'observedAt':(self.now-timedelta(hours=2)).isoformat()}})

    def quotes(self, at):
        q = dict(eventId='game', home='Home', away='Away', league='ncaab',
                 kickoff=self.tip.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(at-timedelta(seconds=10)).isoformat(),
                 timestampScope='market', capturedAt=at.isoformat())
        return [{**q, 'selection':'Home', 'line':-3.5, 'odds':-110},
                {**q, 'selection':'Away', 'line':3.5, 'odds':-110}]

    def setup_game(self, history=True, future_history=False):
        self.db.save('agent-decision', 'ncaab', self.row, self.now-timedelta(hours=2))
        self.db.save('odds', 'ncaab:spreads', {'quotes':self.quotes(self.now)}, self.now)
        if history:
            finals = []
            for i in range(25):
                tip = self.now-timedelta(days=i+1)
                finals.append(dict(eventId=f'history{i}', home='Home', away='Away', league='ncaab',
                                   kickoff=tip.isoformat(), providerUpdatedAt=(tip+timedelta(hours=2)).isoformat(),
                                   homeScore=80+i%4, awayScore=70+i%3, neutral=False, neutralSourceUrl='https://example.com/venue'))
            self.db.save('odds-finals','ncaab',{'results':finals},
                         self.now+timedelta(minutes=1) if future_history else self.now-timedelta(hours=1))

    def schedule_data(self):
        from backend.season_archive import url
        game = dict(home='Home', away='Away', kickoff=self.tip.isoformat(), neutralSite=True,
                    eventId='espn:ncaab:42', sourceEventId='42')
        return dict(contextVersion=4, rolling=True, revision='a'*40, scheduleDigest='b'*64,
                    scheduleUrl=url('ncaab','a'*40), observedAt=self.now.isoformat(), scheduledSites=[game])

    def test_private_schedule_fallback_freezes_source(self):
        from backend.schedule_feed import court
        self.row['basketballResearch'] = {}
        self.setup_game()
        self.db.save('ncaab-ratings', 'ncaab', self.schedule_data(), self.now)
        self.assertIsNone(court(self.db, self.row, self.now))
        row, = register_due(self.db, self.now)
        self.assertEqual(row['neutralSite']['site'], 'neutral')
        self.assertEqual(row['neutralSite']['scheduleDigest'], 'b'*64)
        self.assertTrue(row['forecast'])
        self.assertFalse(row['recommendationsEnabled'])

    def test_private_schedule_guards(self):
        from backend.schedule_feed import court, source_url, target
        from backend.pregame_features import Reader
        data = self.schedule_data()
        game, = data['scheduledSites']
        row = dict(self.row, basketballResearch={})
        def lookup():
            return court(self.db, row, self.now, reader=Reader(self.db, 'ncaab'))
        for change in (dict(scheduleUrl='https://example.org'), dict(scheduleDigest=''), dict(sample=True),
                       dict(observedAt=self.tip.isoformat()), dict(rolling=False),
                       dict(observedAt=(self.now-timedelta(days=1)).isoformat()),
                       dict(scheduledSites=None), dict(scheduledSites=[game,game]),
                       dict(scheduledSites=[dict(game, neutralSite=None)]),
                       dict(scheduledSites=[dict(game, home='Away', away='Home')])):
            with self.subTest(change=change), TemporaryDirectory() as tmp:
                db = Store(Path(tmp) / 'test.sqlite')
                db.save('ncaab-ratings', 'ncaab', dict(data, **change), self.now)
                self.assertIsNone(court(db, row, self.now, reader=Reader(db, 'ncaab')))
        self.db.save('ncaab-ratings', 'ncaab', data, self.now)
        day = '2026-12-25'
        def primary(games, at):
            self.db.save('basketball-sites', target('ncaab',day),
                         dict(sourceUrl=source_url('ncaab',day), games=games), at)
        primary([dict(game, neutralSite=False)], self.now-timedelta(hours=14))
        self.assertIsNone(lookup())
        primary([game], self.now-timedelta(hours=13))
        self.assertEqual(lookup()['site'], 'neutral')
        primary([game,game], self.now-timedelta(minutes=1))
        self.assertIsNone(lookup())
        primary([dict(game,neutralSite=False)], self.now)
        self.assertEqual(lookup()['site'], 'home')

    def test_consensus_agreement_and_risk(self):
        from backend.consensus_trial import blend, context
        self.assertEqual(blend(.51,.52,.50,False),.51)
        self.assertEqual(blend(.51,.51,.55,True),.51)
        self.assertAlmostEqual(blend(.5,.62,.54,False),.51)
        self.assertAlmostEqual(blend(.5,.38,.46,True),.495)
        factors = dict(turnaround=dict(status='partial',values={'home':{'shortObservedTurnaround':True}}),
                       availability=dict(status='partial',players=[dict(status='Out',startsLastFive=3)]))
        self.assertEqual(context(factors),(True,True))
        factors['availability']['players'][0]['status']='Questionable'
        factors['turnaround']['status']='unavailable'
        self.assertEqual(context(factors),(False,False))

    def test_consensus_requires_saved_and_verified_comparison(self):
        from backend.consensus_trial import scores, freeze
        self.setup_game()
        self.db.save('ncaab-ratings','ncaab', dict(observedAt=self.now.isoformat(),
            sourceUrl='https://example.org/boxes', method='paired', teams={
            'Home':dict(netRating=6,opponentAdjustedNet=3,pace=72),
            'Away':dict(netRating=2,opponentAdjustedNet=1,pace=68)}), self.now)
        row, = register_due(self.db,self.now)
        saved = row['consensusTrial']
        self.assertEqual(saved,freeze(row,self.now))
        self.assertFalse(saved['recommendationsEnabled'])
        grade = dict(row['modelComparison']['offer'],settlement='cover')
        def score(r=row, g=grade):
            return scores([(r,self.now,g)])
        self.assertAlmostEqual(score()['brier']['trial'],(1-saved['cover'])**2)
        self.assertEqual(score()['slateDays'],1)
        self.assertFalse(score()['promotionEligible'])
        for key, value in [('consensusTrial',None),('consensusTrial',dict(saved,cover=.99)),
                           ('possessionTrial',None),('pregameFeatures',{}),
                           ('neutralSite',dict(row['neutralSite'],observedAt=self.tip.isoformat()))]:
            self.assertEqual(score(dict(row, **{key:value}))['games'],0)
        self.assertEqual(score(g=dict(grade,settlement='push'))['games'],0)
        self.assertEqual(score(g=dict(grade,line=42))['games'],0)

    def test_possession_trial_is_frozen_on_identical_offer_and_rejects_edits(self):
        from backend.possession_trial import trial, scores
        self.setup_game()
        self.db.save('ncaab-ratings','ncaab', dict(observedAt=self.now.isoformat(),
            sourceUrl='https://example.org/boxes', method='paired', teams={
            'Home':dict(netRating=6,opponentAdjustedNet=3,pace=72),
            'Away':dict(netRating=2,opponentAdjustedNet=1,pace=68)}), self.now)
        row, = register_due(self.db,self.now)
        self.assertEqual(row['possessionTrial'],trial(row,self.now))
        grade = dict(row['modelComparison']['offer'],settlement='loss')
        pairs = [(row,self.now,grade)]
        self.assertEqual(scores(pairs)['games'],1)
        self.assertAlmostEqual(scores(pairs)['trialBrier'],row['possessionTrial']['cover']**2)
        self.assertEqual(scores(pairs, retrospective=True)['games'],0)
        earlier = dict(row)
        earlier.pop('possessionTrial')
        replay = [(earlier, self.now, grade)]
        self.assertEqual(scores(replay)['games'],0)
        result = scores(replay, retrospective=True)
        self.assertTrue(result['retrospective'])
        self.assertFalse(result['promotionEligible'])
        self.assertEqual(result['trialBrier'],scores(pairs)['trialBrier'])
        self.assertNotIn('possessionTrial',earlier)
        for key, change in [('neutralSite',dict(earlier['neutralSite'],observedAt=self.tip.isoformat())),
                            ('possessionTrial',None),('pregameFeatures',{}),('modelComparison',{})]:
            altered = dict(earlier, **{key:change})
            self.assertEqual(scores([(altered,self.now,grade)], retrospective=True)['games'],0)
        self.assertEqual(scores([(earlier,self.now,dict(grade,line=42.5))],retrospective=True)['games'],0)
        grade['settlement']='push'
        self.assertEqual(scores(replay,retrospective=True)['games'],0)
        self.assertEqual(scores(pairs)['games'],0)
        grade['settlement']='cover'
        row['possessionTrial']['cover']=0
        self.assertEqual(scores(pairs)['games'],0)

    def test_first_pass_preserves_early_offer_without_preempting_new_briefs(self):
        self.setup_game()
        extra = dict(self.row, eventId='second',home='Other')
        self.db.save('provider-events','ncaab',dict(source='The Odds API events',
                     providerCoverageOnly=True,events=[extra]),self.now)
        self.assertEqual(register_due(self.db,self.now,existing_briefs_for=('nba',)),[])
        early = register_due(self.db,self.now,existing_briefs_for=('ncaab',))
        self.assertEqual([r['eventId'] for r in early],['game'])
        self.assertIn(early[0]['status'],('test_pass','test_lean'))
        self.assertIsNone(self.db.latest('agent-validation-ncaab','second'))
        later = self.now+timedelta(minutes=12)
        self.assertEqual([r['eventId'] for r in register_due(self.db,later)],['second'])
        self.assertEqual(self.db.latest('agent-validation-ncaab','game')['data']['registeredAt'],self.now.isoformat())

    def test_forecast_status_is_private_and_matches_the_frozen_fixture(self):
        from backend.forecast_status import describe
        from backend.api import _research_reader_view
        from types import SimpleNamespace
        self.setup_game()
        before = describe(self.db,self.row,self.now)
        self.assertEqual(before['opensAt'],(self.tip-timedelta(minutes=75)).isoformat())
        register_due(self.db,self.now)
        saved = describe(self.db,self.row,self.now)
        self.assertEqual(saved,dict(state='recorded',recordedAt=self.now.isoformat()))
        for change in [dict(home='Other'),dict(decisionKey='changed'),dict(sample=True),
                       dict(kickoff=(self.tip+timedelta(minutes=1)).isoformat())]:
            self.assertIsNone(describe(self.db,dict(self.row,**change),self.now))
        reader = SimpleNamespace(state=SimpleNamespace(auth={'mode':'user','subject':'unrelated-reader'}))
        self.assertEqual(_research_reader_view(reader,{'forecastStatus':saved}),{})
        self.assertIsNone(describe(self.db,self.row,self.tip))

    def test_owner_review_replays_frozen_quote_and_marks_changed_price(self):
        from backend.forecast_status import describe, _review
        from copy import deepcopy
        self.setup_game()
        row = register_due(self.db,self.now)[0]
        result = describe(self.db,self.row,self.now,include_review=True)['review']
        self.assertEqual(result['verdict'],'pass')
        self.assertEqual(result['selection'],'Home')
        self.assertEqual(result['market'],.5)
        self.assertAlmostEqual(result['breakEven'],110/210)
        self.assertFalse(result['changed'])
        later = self.now+timedelta(minutes=30)
        quotes = self.quotes(later)
        quotes[0]['odds'] = -115
        self.db.save('odds','ncaab:spreads',{'quotes':quotes},later)
        self.assertEqual(describe(self.db,self.row,later,include_review=True)['review'],dict(result,changed=True))
        for path,key,value in [('evaluation','modelPush',.1),('forecast','model',{}),
                               ('modelComparison','digest','corrupt'),('evaluation','status','test_lean')]:
            bad = deepcopy(row)
            bad[path][key] = value
            self.assertIsNone(_review(self.db,bad,self.now,later))
        for change in (dict(offers=row['offers'][:1]),dict(status='test_lean'),dict(publishPicks=True)):
            self.assertIsNone(_review(self.db,dict(row,**change),self.now,later))
        for change in (dict(scheduleChanged=True),dict(sample=True),dict(away='Other'),dict(publishPicks=True)):
            self.assertIsNone(describe(self.db,dict(self.row,**change),later,include_review=True))
        self.assertIsNone(describe(self.db,self.row,self.tip,include_review=True))

    def test_only_signed_in_owner_gets_review_on_detail(self):
        from fastapi.testclient import TestClient
        from backend import api
        self.setup_game()
        quotes = self.quotes(self.now)
        quotes[0]['odds'] = 100
        self.db.save('odds','ncaab:spreads',{'quotes':quotes},self.now)
        register_due(self.db,self.now)
        client = TestClient(api.app)
        with patch.dict(os.environ,{'JUJU_OWNER_USER':'tester'}), \
             patch.object(api,'read_saved_view',side_effect=lambda read:read(self.db)), \
             patch.object(api,'utcnow',return_value=self.now), \
             patch.object(api,'research_game',return_value=self.row), \
             patch.object(api,'team_history',return_value={}), \
             patch.object(api,'worker_health',return_value={'healthy':False}), \
             patch.object(api.archive_form,'index',return_value={}), \
             patch.object(api.archive_form,'project'):
            for identity in [('user','tester'),('user','reader'),('gateway','tester'),
                             ('cursor','tester'),('service','tester'),('loopback','local-dev'),(None,'required')]:
                with patch.object(api,'identify',return_value=identity):
                    response = client.get('/api/games/ncaab/game')
                    self.assertEqual(response.status_code,200 if identity[0] else 401)
                    self.assertEqual(response.headers['cache-control'],'no-store')
                    if identity == ('user','tester'):
                        review = response.json()['forecastStatus']['review']
                        self.assertEqual(review['verdict'],'lean')
                        self.assertEqual(review['odds'],100)
                        self.assertNotIn('modelFingerprint',response.text)
                    else:
                        self.assertNotIn('"review"',response.text)

    def test_lean_comparison_excludes_passes_and_unsettled_or_void_results(self):
        from backend.forecast_status import lean_comparison
        base = dict(verdict='lean', outcome='cover', line=2, cover=.6, market=.5)
        ignored = [dict(base, verdict='pass')] + [
            dict(base, outcome=result) for result in ('push', 'pending', 'unverified')]
        self.assertEqual(lean_comparison(ignored), {})
        scores = lean_comparison(ignored + [base, dict(base, line=-1, outcome='loss'), dict(base, line=0)])
        self.assertAlmostEqual(scores['all']['modelBrier'], (.16 + .36 + .16) / 3)
        self.assertEqual(scores['all']['marketBrier'], .25)
        self.assertEqual(scores['all']['games'], 3)
        self.assertEqual(scores['underdog']['covers'], 1)
        self.assertEqual(scores['favorite']['covers'], 0)
        self.assertEqual(scores['even']['covers'], 1)

    def test_history_only_for_owner_and_grades_exact_frozen_lean(self):
        from backend import api
        from fastapi.testclient import TestClient
        self.setup_game()
        quotes = self.quotes(self.now)
        quotes[0]['odds'] = 100
        self.db.save('odds','ncaab:spreads',{'quotes':quotes},self.now)
        register_due(self.db,self.now)
        later = self.tip + timedelta(hours=3)
        history = {}
        report(self.db,'ncaab',later,owner_history=history)
        self.assertEqual(history['ncaab']['counts']['lean'],{'pending':1})
        final = dict(self.row,homeScore=86,awayScore=80,providerUpdatedAt=later.isoformat())
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        grade_due(self.db,later)
        client = TestClient(api.app)
        with (patch.dict(os.environ,{'JUJU_OWNER_USER':'owner'}),
              patch.object(api,'read_saved_view',side_effect=lambda read:read(self.db)),
              patch('backend.research_view.utcnow',return_value=later)):
            for identity in [('user','owner'),('user','reader'),('service','owner'),
                             ('gateway','owner'),('loopback','local-dev')]:
                with patch.object(api,'identify',return_value=identity):
                    response = client.get('/api/performance')
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.headers['Cache-Control'],'no-store')
                    if identity != ('user','owner'):
                        self.assertNotIn('forecastHistory',response.text)
                        continue
                    data = response.json()['forecastHistory']['ncaab']
                    self.assertEqual(data['counts'],{'lean':{'cover':1},'pass':{}})
                    self.assertEqual(data['comparison']['all']['covers'], 1)
                    saved = data['recent'][0]
                    self.assertEqual((saved['homeScore'],saved['awayScore'],saved['odds']),(86,80,100))
                    self.assertNotIn('offers',saved)
        grade = self.db.latest('agent-validation-grade-ncaab','game')
        self.db.save('agent-validation-grade-ncaab','game',grade['data'],later)
        report(self.db,'ncaab',later,owner_history=history)
        self.assertEqual(history['ncaab']['counts']['lean'],{'unverified':1})
        self.assertNotIn('awayScore',history['ncaab']['recent'][0])

    def test_pass_is_separate_and_history_not_in_standard_report(self):
        self.setup_game()
        register_due(self.db,self.now)
        history = {}
        public = report(self.db,'ncaab',self.tip,owner_history=history)
        self.assertEqual(history['ncaab']['counts'],{'lean':{},'pass':{'pending':1}})
        self.assertNotIn('forecastHistory',public)
        self.assertNotIn('recent',public)

    def test_forecast_review_counts_skips_and_rejects_duplicate_records(self):
        from backend.forecast_status import describe
        from backend.coverage_board import recent_forecasts
        self.setup_game(history=False)
        row = register_due(self.db,self.now)[0]
        self.assertEqual(describe(self.db,self.row,self.now)['state'],'skipped')
        self.assertIn('1 skipped',recent_forecasts(self.db,self.tip))
        self.db.save('agent-validation-ncaab','game',row,self.now)
        self.assertIsNone(describe(self.db,self.row,self.now))
        self.assertIn('ambiguous registrations',recent_forecasts(self.db,self.tip))

    def test_archive_forecast_requires_separate_matching_postgame_grade(self):
        from backend.season_archive import FILES, SOURCE, url
        from backend.schedule_feed import ET
        self.setup_game(history=False)
        games = []
        for i in range(25):
            tip = self.now-timedelta(days=i+1)
            games.append(dict(eventId=f'espn:ncaab:{100+i}', home='Home', away='Away',
                              kickoff=tip.isoformat(), sourceDay=tip.astimezone(ET).date().isoformat(),
                              homeScore=70+i%5, awayScore=65+i%4, neutral=False))
        self.db.save(SOURCE,'ncaab',dict(league='ncaab', digest=FILES['ncaab'][3],
                     sourceUrl=url('ncaab'), games=games), self.now-timedelta(hours=1))
        frozen = register_due(self.db,self.now)[0]
        self.assertEqual(frozen['historyEvidence']['archiveGames'],25)
        self.assertIn(frozen['status'], {'test_pass','test_lean'})
        self.assertFalse(frozen['publishPicks'])
        later = self.tip+timedelta(hours=3)
        grade_due(self.db,later)
        self.assertEqual(report(self.db,'ncaab',later)['pendingGrades'],1)
        final = dict(self.row, homeScore=90, awayScore=70, providerUpdatedAt=later.isoformat())
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        grade_due(self.db,later)
        self.assertEqual(report(self.db,'ncaab',later)['models'][0]['samples'],1)

    def test_cutoff_registers_one_separate_actual_forecast_and_grades_exact_offer(self):
        self.setup_game()
        registered = register_due(self.db, self.now)
        self.assertEqual(len(registered), 1)
        self.assertIn(registered[0]['status'], {'test_lean','test_pass'})
        self.assertEqual(register_due(self.db, self.now+timedelta(minutes=1)), [])
        self.assertEqual(self.db.latest('agent-decision','ncaab')['data'], self.row)
        later = self.tip+timedelta(hours=3)
        final = dict(self.row, homeScore=90, awayScore=70, providerUpdatedAt=later.isoformat())
        self.db.save('odds-finals','ncaab',{'results':[dict(final, away='Other')]},later)
        grade_due(self.db, later)
        self.assertEqual(report(self.db,'ncaab',later)['pendingGrades'],1)
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        self.db.save('odds-finals','ncaab',{'results':[]},later)
        grade_due(self.db, later)
        grade_due(self.db, later)
        result = report(self.db,'ncaab',later)
        self.assertEqual(result['registeredGames'],1)
        self.assertEqual(result['forecastedGames'],1)
        self.assertEqual(result['models'][0]['samples'],1)
        self.assertEqual(result['models'][0]['marketBrier'],.25)
        self.assertEqual(len(self.db.recent('agent-validation-grade-ncaab','game')),1)

    def test_same_offer_experiments_are_frozen_before_outcomes(self):
        self.setup_game()
        frozen = register_due(self.db, self.now)[0]
        c = frozen['modelComparison']
        self.assertEqual(set(c['alternativeProbabilities']), {'team_only','market_margin_only'})
        self.assertEqual(c['frozenAt'], self.now.isoformat())
        self.assertEqual(len(frozen['modelFingerprint']),64)
        self.assertEqual(c['offer']['capturedAt'],self.now.isoformat())
        later = self.tip+timedelta(hours=3)
        self.db.save('odds-finals','ncaab',{'results':[dict(self.row, homeScore=90, awayScore=70,
                     providerUpdatedAt=later.isoformat())]},later)
        grade_due(self.db,later)
        scored = report(self.db,'ncaab',later)
        self.assertEqual(scored['experimentFrozenGames'],1)
        self.assertEqual(len(scored['experiments']),2)
        for alternative in scored['experiments']:
            self.assertEqual(alternative['games'],1)
            self.assertEqual(alternative['primaryBrier'],scored['models'][0]['brier'])
            self.assertEqual(alternative['sportsbookBrier'],scored['models'][0]['marketBrier'])
            self.assertFalse(alternative['promotionEligible'])
        # A report before kickoff must not see any future grade.
        self.assertFalse(report(self.db,'ncaab',self.now)['experiments'])

    def test_duplicate_registration_and_grade_are_not_double_counted(self):
        self.setup_game()
        original = register_due(self.db,self.now)[0]
        later = self.tip+timedelta(hours=3)
        self.db.save('odds-finals','ncaab',{'results':[dict(self.row,homeScore=90,awayScore=70,
                     providerUpdatedAt=later.isoformat())]},later)
        grade_due(self.db,later)
        provider='agent-validation-grade-ncaab'
        grade=self.db.latest(provider,'game')['data']
        self.db.save(provider,'game',grade,later)
        result=report(self.db,'ncaab',later)
        self.assertEqual(result['duplicateGrades'],2)
        self.assertEqual(result['pendingGrades'],1)
        self.assertEqual(result['experiments'],[])
        self.db.save('agent-validation-ncaab','game',original,self.now)
        result=report(self.db,'ncaab',later)
        self.assertEqual(result['ambiguousRegistrations'],2)
        self.assertEqual(result['registeredGames'],0)

    def test_tampered_settlement_rejected(self):
        self.setup_game()
        register_due(self.db,self.now)
        later=self.tip+timedelta(hours=3)
        from backend.agent_cycle import settle
        snap=self.db.latest('agent-validation-ncaab','game')
        row=snap['data']
        evaluated=row['evaluation']['evaluatedOffer']
        match=[q for q in row['offers'] if q['selection']==evaluated['selection']]
        grade=settle(match,dict(self.row,homeScore=90,awayScore=70,providerUpdatedAt=later.isoformat()))[0]
        self.db.save('odds-finals','ncaab',{'results':[dict(self.row,homeScore=90,awayScore=70,
                     providerUpdatedAt=later.isoformat())]},later)
        final_id=self.db.latest('odds-finals','ncaab')['snapshotId']
        grade['settlement']='loss' if grade['settlement']=='cover' else 'cover'
        self.db.save('agent-validation-grade-ncaab','game',dict(eventId='game',protocol='cutoff-v1',
                      registrationId=snap['snapshotId'],offer=grade,finalSnapshotId=final_id),later)
        result=report(self.db,'ncaab',later)
        self.assertEqual(result['invalidGrades'],1)
        self.assertFalse(result['models'])
        self.assertFalse(result['experiments'])

    def test_grade_arithmetic_without_matching_source_receipt_is_not_enough(self):
        self.setup_game()
        register_due(self.db,self.now)
        later=self.tip+timedelta(hours=3)
        from backend.agent_cycle import settle
        snap=self.db.latest('agent-validation-ncaab','game')
        row=snap['data']
        match=[q for q in row['offers'] if q['selection']==row['evaluation']['evaluatedOffer']['selection']]
        grade=settle(match,dict(self.row,homeScore=90,awayScore=70,providerUpdatedAt=later.isoformat()))[0]
        # The saved final has different scores, even though the claimed grade's arithmetic is valid.
        self.db.save('odds-finals','ncaab',{'results':[dict(self.row,homeScore=91,awayScore=70,
                     providerUpdatedAt=later.isoformat())]},later)
        final_id=self.db.latest('odds-finals','ncaab')['snapshotId']
        self.db.save('agent-validation-grade-ncaab','game',dict(eventId='game',protocol='cutoff-v1',
                     registrationId=snap['snapshotId'],offer=grade,finalSnapshotId=final_id),later)
        result=report(self.db,'ncaab',later)
        self.assertEqual(result['invalidGrades'],1)
        self.assertFalse(result['experiments'])

    def test_late_arriving_training_data_is_not_backfilled(self):
        self.setup_game(future_history=True)
        result = register_due(self.db,self.now)[0]
        self.assertEqual(result['reason'],'insufficient_verified_finals')
        later = self.tip+timedelta(hours=3)
        result = report(self.db,'ncaab',later)
        self.assertEqual(result['abstentionReasons'],{'insufficient_verified_finals':1})
        self.assertEqual(result['forecastedGames'],0)

    def test_missed_cutoff_abstains_and_refuses_late_freeze(self):
        self.setup_game()
        late = self.tip-timedelta(minutes=59)
        self.assertFalse(in_cutoff({**self.row,'savedAt':self.now.isoformat()},late))
        self.assertEqual(register_due(self.db, late)[0]['reason'],'cutoff_window_missed')

    def test_worker_busy_does_not_collect_or_replace_receipt(self):
        self.db.save('scheduler-receipt','worker',{'status':'ok'},self.now)
        other = Store(self.db.path)
        client = Providers(other, lambda *_: self.fail('network'), lambda: self.now)
        with self.db.exclusive('agent'):
            with self.assertRaises(ResearchBusy):
                with other.exclusive('agent'):
                    pass
            self.assertEqual(cycle(client,collect=True)['status'],'busy')
        self.assertEqual(self.db.latest('scheduler-receipt','worker')['data']['status'],'ok')
        with other.exclusive('agent'):
            pass

    def test_stale_worker_receipt_is_not_healthy(self):
        self.db.save('scheduler-receipt','worker',{'status':'ok',
                    'finishedAt':(self.now-timedelta(hours=2)).isoformat()},self.now-timedelta(hours=2))
        self.assertTrue(any('15 minutes' in a['detail'] for a in ops_health(self.db,self.now)['alerts']))

    def test_research_batch_advances_past_cached_games_and_checks_identity(self):
        games = [{**self.row,'eventId':str(i),'line':-3.5} for i in range(8)]
        calls = []
        def transport(body,key):
            calls.append(body)
            return {'output_text':json.dumps({'summary':'Checked.','sources':['https://example.com/a']}),
                    'output':[{'content':[{'annotations':[{'url':'https://example.com/a'}]}]}]}
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test'},clear=False):
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),6)
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),2)
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),0)
            research_game(self.db,{**games[0],'away':'Different'},self.now,transport)
        self.assertEqual(len(calls),9)

    def test_site_from_pregame_schedule_enables_private_evaluation(self):
        from backend.schedule_feed import source_url
        self.row.pop('basketballResearch')
        self.setup_game()
        day='2026-12-25'
        game=dict(home='Home',away='Away',eventId='espn:ncaab:123',sourceEventId='123',
                  kickoff=self.tip.isoformat(),neutralSite=True)
        self.db.save('basketball-sites','ncaab:'+day,dict(games=[game],sourceUrl=source_url('ncaab',day)),
                     self.now-timedelta(minutes=1))
        record=register_due(self.db,self.now)[0]
        self.assertEqual(record['neutralSite']['site'],'neutral')
        self.assertFalse(record['recommendationsEnabled'])
        self.assertIn(record['status'], {'test_lean','test_pass'})

    def test_incomplete_first_book_does_not_hide_a_valid_pair(self):
        self.setup_game()
        quotes=self.quotes(self.now)
        self.db.save('odds','ncaab:spreads',{'quotes':[dict(quotes[0],bookKey='draftkings')]
                     + [dict(q,bookKey='fanduel') for q in quotes]},self.now)
        record=register_due(self.db,self.now)[0]
        self.assertEqual(record['evaluation']['evaluatedOffer']['bookKey'],'fanduel')
        self.assertEqual(len(record['offers']),3)

    def test_shifted_forecast_needs_two_scores_and_is_excluded_after_correction(self):
        from backend.schedule_feed import ET, source_url
        self.setup_game()
        register_due(self.db, self.now)
        later = self.tip + timedelta(hours=3)
        final = dict(self.row, homeScore=90, awayScore=70, providerUpdatedAt=later.isoformat(),
                     kickoff=(self.tip + timedelta(minutes=2)).isoformat())
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        grade_due(self.db,later)
        self.assertEqual(report(self.db,'ncaab',later)['pendingGrades'],1)
        day = self.tip.astimezone(ET).date().isoformat()
        score = dict(self.row, eventId='espn:ncaab:100', sourceEventId='100',homeScore=90,awayScore=70)
        data = dict(ok=True,day=day,sourceUrl=source_url('ncaab',day),games=[score])
        self.db.save('training-finals-ncaab',day,data,later)
        grade_due(self.db,later)
        grade_due(self.db,later)
        self.assertEqual(len(self.db.recent('agent-validation-grade-ncaab','game')),1)
        self.assertEqual(report(self.db,'ncaab',later)['models'][0]['samples'],1)
        self.db.save('training-finals-ncaab',day,dict(data,games=[dict(score,homeScore=88)]),later)
        result = report(self.db,'ncaab',later)
        self.assertEqual(result['pendingGrades'],1)
        self.assertEqual(result['models'],[])

    def test_duplicate_forecast_registration_is_not_written_or_counted(self):
        self.setup_game()
        record = register_due(self.db,self.now)[0]
        self.db.save('agent-validation-ncaab','game',record,self.now)
        later = self.tip+timedelta(hours=3)
        final = dict(self.row,homeScore=90,awayScore=70,providerUpdatedAt=later.isoformat())
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        grade_due(self.db,later)
        self.assertIsNone(self.db.latest('agent-validation-grade-ncaab','game'))
        self.assertEqual(report(self.db,'ncaab',later)['forecastedGames'],0)
