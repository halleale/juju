from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.basketball_shadow_margin import basketball_forecast
from backend.coverage_board import coverage, render
from backend.historical_finals import as_of_finals
from backend.providers import Providers, ProviderError
from backend.schedule_feed import parse, source_url
from backend.store import Store
from backend.tests.test_schedule_feed import fixture, NOW, DAY
from backend.training_results import collect


def final(day=DAY, eid='101', **overrides):
    raw = json.loads(fixture(day=day,eid=eid))
    comp = raw['events'][0]['competitions'][0]
    comp.update(neutralSite=False, status={'type':dict(state='post',name='STATUS_FINAL',completed=True)})
    comp.update(overrides)
    for team,score in zip(comp['competitors'], ('89','72')):
        team['score'] = score
    return raw


class TrainingCoverageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name)/'local.sqlite')
        self.row = dict(league='ncaab',home='Home',away='<img>',eventId='g1',
                        kickoff=(NOW+timedelta(minutes=65)).isoformat())

    def test_final_parser_requires_completed_status_and_site(self):
        for raw in (final(neutralSite=None), final(neutralSite='false'), json.loads(fixture()),
                    final(status={'type':dict(state='post',name='STATUS_FINAL',completed=False)})):
            self.assertEqual(parse(json.dumps(raw),'ncaab',DAY,finals=True),[])
        for score in ('72', '-1', '251', '99.1', None):
            raw = final()
            raw['events'][0]['competitions'][0]['competitors'][0]['score'] = score
            self.assertEqual(parse(json.dumps(raw),'ncaab',DAY,finals=True),[])
        self.assertEqual(parse(json.dumps(final()),'ncaab',DAY),[])

    def test_capped_collection_and_retry(self):
        calls = []
        def offline(url):
            calls.append(url)
            raise ProviderError('offline')
        client = Providers(self.db, offline, lambda:NOW)
        result = collect(client,'nba')
        self.assertEqual(result['failed'],2)
        self.assertEqual(set(result['failures'].values()),{'transport_or_source_unavailable'})
        self.assertNotIn('offline',str(self.db.latest('training-finals-nba')))
        collect(client,'nba')
        self.assertEqual(len(set(calls)),4)
        client.clock = lambda:NOW+timedelta(hours=7)
        collect(client,'nba')
        self.assertIn(calls[-2], calls[:2])
        self.assertNotIn(calls[-1], calls[:4])
        self.assertNotIn(calls[-2], calls[-1:])

    def test_access_denial_stops_batch_and_new_day_precedes_archive_retry(self):
        calls = []
        def denied(url):
            calls.append(url)
            raise ProviderError('Provider returned HTTP 403')
        client = Providers(self.db, denied, lambda:NOW)
        result = collect(client,'ncaab',limit=4)
        self.assertEqual(result['dates'],1)
        self.assertEqual(result['holdReason'],'http_403')
        self.assertEqual(result['unseenDates'],119)
        client.clock = lambda:NOW+timedelta(hours=5)
        self.assertEqual(collect(client,'ncaab')['dates'],0)
        client.clock = lambda:NOW+timedelta(days=1)
        self.assertEqual(collect(client,'ncaab')['dates'],1)
        self.assertEqual(len(calls),2)
        self.assertIn('dates=20261226',calls[-1])

    def test_archive_filters_offseason_and_retries_but_preserves_new_finals(self):
        from backend.season_archive import FILES, SOURCE, url
        from backend.schedule_feed import ET
        first = NOW - timedelta(days=3)
        day = first.astimezone(ET).date().isoformat()
        data = dict(league='nba',digest=FILES['nba'][3],sourceUrl=url('nba'),
                    games=[dict(sourceDay=day,kickoff=first.isoformat())])
        self.db.save(SOURCE,'nba',data,NOW-timedelta(hours=1))
        self.db.save('training-finals-nba',day,dict(ok=False,reason='http_403'),NOW-timedelta(hours=9))
        calls = []
        def offline(link):
            calls.append(link)
            raise ProviderError('offline')
        client = Providers(self.db,offline,lambda:NOW)
        result = collect(client,'nba',limit=4)
        self.assertEqual(result['archiveFirstDay'],day)
        self.assertEqual(result['deferredDates'],88)
        self.assertEqual(len(calls),2)
        self.assertIn('dates=20261225',calls[0])
        self.assertIn('dates=20261224',calls[1])
        self.db.save(SOURCE,'nba',dict(data,digest='wrong'),NOW)
        self.assertIsNone(collect(client,'nba')['archiveFirstDay'])

    def test_full_model_lookback_and_bounded_retry(self):
        from backend.training_results import _dates
        for league, window in [('nba',90),('ncaab',120)]:
            pending, _, _, _ = _dates(self.db,league,NOW)
            self.assertEqual(len(pending),window)
            for day in pending[:-1]:
                self.db.save('training-finals-'+league,day,dict(day=day,ok=True,games=[]),NOW)
            self.assertEqual(_dates(self.db,league,NOW)[0],pending[-1:])
            calls = []
            def offline(url):
                calls.append(url)
                raise ProviderError('offline')
            client = Providers(self.db,offline,lambda:NOW)
            result = collect(client,league,limit=99)
            self.assertEqual(result['pendingRetry'],1)
            self.assertEqual(result['successfulDates'],window-1)
            self.assertEqual(result['unseenDates'],0)
            self.assertIn(pending[-1].replace('-',''),calls[0])
            self.assertEqual(collect(client,league)['dates'],0)

    def test_retry_burst_cannot_hide_training_history(self):
        game = parse(json.dumps(final()),'ncaab',DAY,finals=True)[0]
        at = NOW + timedelta(days=1)
        self.db.save('training-finals-ncaab',DAY,dict(games=[game],day=DAY,ok=True,
                     sourceUrl=source_url('ncaab',DAY)),at)
        for _ in range(245):
            self.db.save('training-finals-ncaab','2026-12-25',dict(ok=False,day='2026-12-25'),at)
        games, _ = as_of_finals(self.db,'ncaab',at+timedelta(hours=1),120)
        self.assertEqual(len(games),1)

    def test_summary_flags_unrecorded_slot(self):
        from backend.coverage_board import collection_summary
        self.db.save('scheduler-receipt','worker',dict(startedAt=NOW.isoformat(),status='ok',
                     validationStatus='ok'),NOW)
        self.assertIn('Collection completed',collection_summary(self.db,NOW))
        self.assertIn('no completion',collection_summary(self.db,NOW+timedelta(minutes=40)))

    def test_training_only_after_observation_and_never_for_grading(self):
        def transport(url):
            day = url.split('dates=')[1][:8]
            return json.dumps(final(f'{day[:4]}-{day[4:6]}-{day[6:]}',day)), {}
        client = Providers(self.db,transport,lambda:NOW)
        for _ in range(10):
            self.assertEqual(collect(client,'ncaab')['games'],2)
        self.assertEqual(as_of_finals(self.db,'ncaab',NOW,120)[0],[])
        cutoff = NOW+timedelta(seconds=1)
        games, stats = as_of_finals(self.db,'ncaab',cutoff,120)
        self.assertEqual(stats['scoreboardGames'],20)
        self.assertFalse(self.db.latest('odds-finals','ncaab'))
        self.assertFalse(self.db.latest('agent-validation-ncaab'))
        result = basketball_forecast('ncaab',games[0]['home'],games[0]['away'],cutoff,2,games,neutral=False)
        self.assertFalse(result['publishPicks'])
        row = dict(games[0], eventId='native', providerUpdatedAt=(NOW-timedelta(minutes=5)).isoformat(),
                   neutralSourceUrl='https://example.com')
        self.db.save('odds-finals','ncaab',dict(results=[row]),NOW)
        self.assertEqual(as_of_finals(self.db,'ncaab',cutoff,120)[1]['scoreboardGames'],19)

    def test_ambiguous_results_held(self):
        games = [parse(json.dumps(final(eid=e)),'ncaab',DAY,finals=True)[0] for e in ('1','2')]
        self.db.save('training-finals-ncaab',DAY,dict(games=games,day=DAY,ok=True,
                     sourceUrl=source_url('ncaab',DAY)),NOW+timedelta(days=1))
        self.assertEqual(as_of_finals(self.db,'ncaab',NOW+timedelta(days=2),120)[0],[])

    def test_board_refuses_changed_match_and_escapes_names(self):
        self.db.save('provider-events','ncaab',dict(source='The Odds API events',
                     providerCoverageOnly=True,events=[self.row]),NOW)
        report = dict(self.row,state='live',verification='linked',researchedAt=NOW.isoformat())
        self.db.save('web-research','ncaab:g1',report,NOW)
        games,_ = coverage(self.db,NOW)
        self.assertEqual(games[0]['research'],'Current')
        self.assertEqual(games[0]['state'],'No saved brief')
        self.db.save('web-research','ncaab:g1',dict(report,kickoff=NOW.isoformat()),NOW)
        self.assertEqual(coverage(self.db,NOW)[0][0]['research'],'Missing')
        html = render(self.db,NOW)
        self.assertIn('&lt;img&gt;',html)
        self.assertNotIn('<img>',html)
