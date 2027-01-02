from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.fixture_coverage import report as coverage_report, schedule_status
from backend.historical_finals import as_of_finals
from backend.notifications import claim_batch
from backend.providers import Providers
from backend.shadow_cycle import _nfl
from backend.store import Store
from backend.validation import register_due, report
from backend.validation_metrics import score_summary
from backend.worker import cycle


class CoverageModelTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'test.sqlite')
        self.now = datetime(2026, 12, 26, 18, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(minutes=70)
        self.fixture = dict(eventId='g1', home='Home', away='Away', kickoff=self.tip.isoformat())

    def listing(self, rows, at=None):
        self.db.save('provider-events', 'nba', dict(source='The Odds API events',
                    providerCoverageOnly=True, events=rows), at or self.now)

    def test_schedule_only_game_registered_even_without_a_market(self):
        self.listing([self.fixture])
        rows = register_due(self.db, self.now)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['reason'], 'no_saved_brief')
        self.assertIsNone(rows[0]['originalDecisionKey'])
        self.assertEqual(register_due(self.db, self.now+timedelta(minutes=1)), [])
        later = self.tip+timedelta(minutes=1)
        result = report(self.db, 'nba', later)
        self.assertEqual(result['abstentionReasons'], {'no_saved_brief': 1})
        self.assertEqual(result['fixtureCoverage']['registrationRate'], 1)
        self.assertFalse(result['fixtureCoverage']['officialComplete'])

    def test_missing_entire_cutoff_is_counted_without_backfilled_forecast(self):
        early = self.now-timedelta(hours=3)
        self.listing([self.fixture], early)
        self.assertEqual(register_due(self.db, early), [])
        later = self.tip+timedelta(hours=1)
        self.assertEqual(register_due(self.db, later), [])
        coverage = coverage_report(self.db, 'nba', later)
        self.assertEqual(coverage['knownBeforeCutoffEnd'], 1)
        self.assertEqual(coverage['missingRegistration'], 1)
        self.assertEqual(coverage['registrationRate'], 0)
        self.assertEqual(report(self.db, 'nba', later)['forecastedGames'], 0)

    def test_late_discovery_and_duplicate_identities_are_not_good_coverage(self):
        late = self.tip-timedelta(minutes=30)
        self.listing([self.fixture, dict(self.fixture, eventId='g2')], late)
        self.assertEqual(register_due(self.db, late), [])
        result = coverage_report(self.db, 'nba', self.tip+timedelta(minutes=1))
        self.assertEqual(result['ambiguousIdentity'], 1)
        self.assertIsNone(result['registrationRate'])

    def test_empty_fresh_schedule_is_not_missing_or_official_complete(self):
        self.listing([])
        self.assertEqual(schedule_status(self.db, 'nba', self.now)['listedUpcoming'], 0)
        self.assertFalse(schedule_status(self.db, 'nba', self.now)['officialComplete'])
        self.assertEqual(schedule_status(self.db, 'nba', self.now+timedelta(hours=13))['state'], 'stale')
        self.assertEqual(schedule_status(self.db, 'nfl', self.now)['state'], 'unavailable')

    def test_provider_hold_does_not_prevent_free_saved_validation(self):
        self.listing([self.fixture])
        with patch.dict('os.environ', {'JUJU_RUNTIME_ROLE':'worker','JUJU_LIVE_COLLECTION':'0'}, clear=False):
            result = cycle(Providers(self.db, clock=lambda: self.now), collect=True)
        self.assertEqual(result['status'], 'held')
        self.assertEqual(result['validationRegistrations'], 1)
        self.assertEqual(self.db.usage('odds', self.now)['dailyReservedCredits'], 0)

    def test_live_budget_block_persists_validation_and_dedup_incident(self):
        from backend.worker import _cycle
        from backend.store import BudgetExceeded
        self.listing([self.fixture])
        diagnostic = {'claimId':'test-claim','status':'mismatch','observedDebit':0}
        with patch.dict('os.environ', {'JUJU_PUBLIC_SCHEDULE':'0','JUJU_ALERT_WEBHOOK':''}), \
                patch('backend.worker.run',side_effect=BudgetExceeded('usage differs')), \
                patch('backend.collection_control.diagnose_held_quota',return_value=diagnostic):
            result = _cycle(Providers(self.db,clock=lambda:self.now), True, False,
                            False, False, 1800, 'cron')
        self.assertEqual(result['status'],'budget_blocked')
        self.assertEqual(result['validationStatus'],'ok')
        self.assertEqual(result['validationRegistrations'],1)
        self.assertEqual(result['alerts'][0]['kind'],'odds_quota_mismatch')
        self.assertEqual(len(result['alerts'][0]['incidentId']),64)
        self.assertEqual(self.db.latest('scheduler-receipt','worker')['data'],result)
        self.assertEqual(self.db.usage('odds',self.now)['dailyReservedCredits'],0)

    def test_asof_history_joins_multiple_receipts_and_excludes_conflicts(self):
        def final(i, **changes):
            start = self.now-timedelta(days=i+1)
            return dict(dict(eventId=str(i), home='Home', away='Away', kickoff=start.isoformat(),
                        providerUpdatedAt=(start+timedelta(hours=3)).isoformat(), homeScore=100,
                        awayScore=92, neutral=False, neutralSourceUrl='https://example.com/venue'), **changes)
        self.db.save('odds-finals','nba', {'results':[final(5),final(4),final(3)]}, self.now-timedelta(days=1))
        self.db.save('odds-finals','nba', {'results':[final(3),final(2),final(4, homeScore=110),
                                                           final(1, neutralSourceUrl=None)]}, self.now-timedelta(hours=1))
        self.db.save('odds-finals','nba', {'results':[final(0)]}, self.now+timedelta(minutes=1))
        rows, proof = as_of_finals(self.db,'nba',self.now,90)
        self.assertEqual({r['eventId'] for r in rows}, {'2','3','5'})
        self.assertEqual(proof['excluded'], {'result_conflict':1,'venue_missing_or_conflicting':1})
        self.assertEqual(len(proof['historyDigest']),64)

    def test_block_resampling_reports_uncertainty_not_automatic_approval(self):
        def term(day):
            return {'tip':self.now+timedelta(days=day),'probability':.6,'outcome':1,
                    'brier':.16,'marketBrier':.25,'logLoss':.51,'marketLogLoss':.69}
        short = score_summary([term(0)]*40)
        self.assertEqual(short['slateDays'],1)
        self.assertIsNone(short['brierImprovement95'])
        many = score_summary([term(i) for i in range(12)])
        self.assertAlmostEqual(many['brierImprovement95'][0],.09)
        self.assertAlmostEqual(many['brierImprovement95'][1],.09)
        self.assertEqual(many['calibration'][6]['n'],12)
        self.assertEqual(many['uncertaintyStatus'],'exploratory_slate_bootstrap')

    def test_operational_notifications_cooldown_and_no_noise_from_scheduled_checks(self):
        alert = {'kind':'feed','league':'nba','detail':'Stale market'}
        scheduled = {'kind':'scheduled_recheck','trigger':'scheduled_recheck','detail':'Check'}
        change = {'kind':'injury_flip','trigger':'injury_flip','eventId':'g1',
                  'generatedAt':self.now.isoformat(),'detail':'Changed status'}
        self.assertEqual(claim_batch(self.db,[alert,scheduled,change],self.now),[alert,change])
        self.assertEqual(claim_batch(self.db,[alert,change],self.now+timedelta(minutes=5)),[])
        self.assertEqual(claim_batch(self.db,[alert,change],self.now+timedelta(hours=2)),[alert])

    def test_quota_mismatch_alert_only_once_per_incident(self):
        alert = {'kind':'odds_quota_mismatch','incidentId':'a','detail':'Held'}
        other = {**alert,'incidentId':'b'}
        self.assertEqual(claim_batch(self.db,[alert],self.now),[alert])
        self.assertEqual(claim_batch(self.db,[alert,other],self.now+timedelta(hours=4)),[other])

    def test_nfl_dated_artifact_requires_frozen_training_and_source_capture(self):
        row = dict(self.fixture, league='nfl', decisionKey='d1', savedAt=self.now.isoformat())
        offers = []
        for book in ('draftkings','fanduel','betmgm'):
            for side, line in [('Home',-3.5),('Away',3.5)]:
                offers.append(dict(self.fixture, league='nfl', market='Spread', selection=side,
                                   bookKey=book, line=line, odds=-110, capturedAt=self.now.isoformat(),
                                   providerUpdatedAt=(self.now-timedelta(seconds=10)).isoformat()))
        row['offers'] = offers
        stats = {'games':8,'passOff':.1,'passAllowed':.1,'sackTakenRate':.05,'sackMadeRate':.06}
        row['nflMatchupStats'] = dict(observedAt=(self.now-timedelta(days=1)).isoformat(),
                                    source='https://example.com/stats', teams={'Home':stats,'Away':stats})
        day = self.tip.date().isoformat()
        self.db.save('nfl-shadow',day,{'rows':[row]},self.now)
        capture = self.db.latest('nfl-shadow',day)['snapshotId']
        artifact = {'version':'nfl-margin-v1','trainGames':500,'trainingLastSeason':2025,
                    'trainingHash':'a'*64,'sourceCaptureId':capture,'publishPicks':False,
                    'forecasts':[dict(eventId='g1', decisionKey='d1', kickoff=self.tip.isoformat(),
                        frozenAt=self.now.isoformat(), sourceCaptureId=capture,
                        statsObservedAt=row['nflMatchupStats']['observedAt'], quote=offers[0], oppositeQuote=offers[1],
                        model={'cover':.55,'push':0.,'loss':.45},
                        modelContext={'league':'nfl','eventId':'g1','homeLine':-3.5,
                                      'cutoff':(self.tip-timedelta(minutes=60)).isoformat(),'modelVersion':'nfl-margin-v1'})]}
        self.db.save('nfl-margin-forecast',day,artifact,self.now)
        response = _nfl(self.db,row,self.now)
        self.assertIn(response['status'],{'test_lean','test_pass'})
        self.assertEqual(response['historyEvidence']['sourceCaptureId'],capture)
        self.assertIsNone(response['modelComparison'])  # legacy artifact, not labeled as frozen new revision
        from backend.model_experiments import fingerprint
        artifact['modelFingerprint'] = fingerprint('nfl','nfl-margin-v1','a'*64)
        artifact['forecasts'][0]['modelVariants'] = {
            'without_passing':{'cover':.50,'push':0.,'loss':.50},
            'without_pressure':{'cover':.53,'push':0.,'loss':.47}}
        self.db.save('nfl-margin-forecast',day,artifact,self.now)
        frozen = _nfl(self.db,row,self.now)
        self.assertEqual(frozen['modelFingerprint'],artifact['modelFingerprint'])
        self.assertEqual(set(frozen['modelComparison']['alternativeProbabilities']),{'without_passing','without_pressure'})
        self.db.save('nfl-margin-forecast',day,{**artifact,'trainingLastSeason':2026},self.now)
        self.assertEqual(_nfl(self.db,row,self.now)['reason'],'forecast_training_provenance_unverified')

    def test_history_uses_only_sites_frozen_before_tip(self):
        tip=self.now-timedelta(days=1)
        final=dict(self.fixture,kickoff=tip.isoformat(),homeScore=90,awayScore=86,
                   providerUpdatedAt=(tip+timedelta(hours=3)).isoformat())
        self.db.save('odds-finals','nba',{'results':[final]},self.now)
        for minutes, expected in [(1,0),(-65,1)]:
            frozen=tip+timedelta(minutes=minutes)
            record=dict(self.fixture,league='nba',kickoff=tip.isoformat(),registeredAt=frozen.isoformat(),
                        neutralSite=dict(site='home',status='verified',sourceUrl='https://example.com/venue',
                                         observedAt=frozen.isoformat()))
            self.db.save('agent-validation-nba','g1',record,frozen)
            self.assertEqual(len(as_of_finals(self.db,'nba',self.now,90)[0]),expected)
