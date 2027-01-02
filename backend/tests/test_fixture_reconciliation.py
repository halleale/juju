from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.ask import answer
from backend.cadence_replay import cadence_replay
from backend.fixture_coverage import observe, report
from backend.research_view import game, saved_upcoming_all, slate, slate_summary
from backend.store import Store
from backend.validation import PROTOCOL


class ReconciliationTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'test.sqlite')
        self.now = datetime(2026, 12, 29, 18, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(minutes=90)
        self.row = dict(league='nba', eventId='market1', home='Boston Celtics', away='Miami Heat',
                        kickoff=self.tip.isoformat(), fixtureSource='provider_schedule')
        self.public = dict(self.row, eventId='nba:official:123', fixtureSource='public_scoreboard',
                           kickoff=self.tip.astimezone(timezone(timedelta(hours=-5))).isoformat())

    def save(self, **changes):
        at = self.now - timedelta(minutes=10)
        saved = dict(self.row, decisionKey='frozen', savedAt=at.isoformat(), offers=[{'line':-2}])
        self.db.save('agent-decision', 'nba', saved, at)
        listing = dict(self.row, **changes)
        self.db.save('provider-events', 'nba', dict(events=[listing], source='The Odds API events',
                     providerCoverageOnly=True), self.now)
        return listing

    def test_new_listing_hides_prior_prices_for_all_readers(self):
        listing = self.save(kickoff=(self.tip + timedelta(minutes=5)).isoformat())
        for view in (slate_summary, slate):
            with self.db.read_scope():
                row, = view(self.db,'nba',self.now)['leagues']['nba']['games']
            self.assertTrue(row['scheduleChanged'])
            self.assertEqual(row['kickoff'], listing['kickoff'])
            self.assertEqual(row['offers'], [])
        self.assertTrue(game(self.db, 'nba', 'market1', self.now)['scheduleOnly'])
        self.assertIn('No verified offer', answer(self.db,'Celtics vs Heat', now=self.now)['answer'])
        self.assertEqual(saved_upcoming_all(self.db, self.now), [])
        self.assertEqual(self.db.latest('agent-decision','nba')['data']['offers'], [{'line':-2}])

    def test_start_moved_earlier_cannot_return_from_saved_market_fallback(self):
        self.save(kickoff=(self.now+timedelta(minutes=1)).isoformat())
        self.db.save('odds','nba:spreads',dict(quotes=[self.row]),self.now-timedelta(minutes=5))
        later = self.now+timedelta(minutes=2)
        self.assertIsNone(game(self.db,'nba','market1',later))
        for view in (slate_summary, slate):
            self.assertEqual(view(self.db,'nba',later)['leagues']['nba']['games'], [])

    def test_reversed_sides_are_never_repriced(self):
        self.save(home='Miami Heat', away='Boston Celtics')
        self.assertTrue(game(self.db,'nba','market1',self.now)['scheduleChanged'])
        self.assertEqual(saved_upcoming_all(self.db,self.now), [])

    def test_equal_utc_times_keep_original(self):
        self.save(kickoff=self.public['kickoff'])
        row, = saved_upcoming_all(self.db,self.now)
        self.assertEqual(row['decisionKey'],'frozen')

    def test_public_and_market_ids_count_once_without_backdating(self):
        observe(self.db, [self.public], self.now)
        at = self.now + timedelta(minutes=20)
        observe(self.db, [self.row], at)
        self.db.save('agent-validation-nba','market1',dict(self.row, registeredAt=at.isoformat(), protocol=PROTOCOL),at)
        result = report(self.db,'nba',self.tip)
        self.assertEqual((result['crossSourceMatches'],result['registeredBeforeStart']), (1,1))
        replay = cadence_replay(self.db,self.tip)['leagues']['nba']
        self.assertEqual(replay['games'],1)
        self.assertEqual(replay['registeredEvidence'], {'noSavedOffers':1})
        observe(self.db,[dict(self.row,kickoff=(self.tip+timedelta(days=1)).isoformat())],at)
        self.assertEqual(report(self.db,'nba',self.tip)['ambiguousIdentity'],1)
        self.assertEqual(cadence_replay(self.db,self.tip)['games'],0)

    def test_exact_tip_alias_listing_is_omitted_from_reports_only(self):
        from backend.validation import report as validation_report
        from backend.fixture_coverage import redundant_listings
        market = dict(self.row, home='Georgia St Panthers', away='Southern Miss Golden Eagles',
                      league='ncaab', fixtureSource='saved_brief', originalDecisionKey='saved',
                      registeredAt=self.now.isoformat(), protocol=PROTOCOL,
                      status='not_evaluated', reason='neutral_site_unverified')
        public = dict(market, home='Georgia State Panthers', fixtureSource='public_scoreboard',
                      eventId='espn:ncaab:123', originalDecisionKey=None, reason='no_saved_brief')
        observe(self.db, [market,public], self.now)
        for row in (market,public):
            self.db.save('agent-validation-ncaab', row['eventId'], row, self.now)
        result = validation_report(self.db,'ncaab',self.tip)
        self.assertEqual(result['registeredGames'], 1)
        self.assertEqual(result['duplicateScheduleListings'], 1)
        self.assertEqual(result['abstentionReasons'], {'neutral_site_unverified':1})
        self.assertEqual(result['fixtureCoverage']['observedGames'], 1)
        self.assertEqual(len(self.db.recent('agent-validation-ncaab')), 2)
        for change in (dict(offers=[{}]), dict(eventId='other'), dict(status='test_pass'),
                       dict(home=market['away'],away=market['home']),
                       dict(kickoff=(self.tip+timedelta(minutes=1)).isoformat())):
            self.assertFalse(redundant_listings([dict(data=market),dict(data=dict(public, **change))], 'ncaab'))
        self.assertFalse(redundant_listings([dict(data=r) for r in (market,public,market)], 'ncaab'))

    def test_schedule_gap_uses_only_recent_matching_scans(self):
        from backend.validation import _schedule_gap
        tip = self.now+timedelta(minutes=65)
        public = dict(self.public,kickoff=tip.isoformat())
        quote = dict(self.row,market='Spread',kickoff=(tip+timedelta(minutes=11)).isoformat())
        def gap(quotes, minutes=0, sample=False, rows=()):
            snap = dict(ingestedAt=(self.now-timedelta(minutes=minutes)).isoformat(),
                        data=dict(quotes=quotes, sample=sample))
            return _schedule_gap(public, rows, snap, self.now)
        brief = dict(quote,fixtureSource='saved_brief',kickoff=(tip+timedelta(minutes=10)).isoformat())
        self.assertEqual(gap([quote],rows=[brief]), 'spread_scan_outside_window')
        current = dict(quote,kickoff=tip.isoformat())
        self.assertEqual(gap([current]), 'spread_without_saved_brief')
        self.assertEqual(gap([current],rows=[brief]), 'schedule_market_conflict')
        self.assertEqual(gap([current,dict(current,eventId='other')]), 'schedule_market_conflict')
        self.assertEqual(gap([dict(current,away='Other')]), 'no_matching_spread_in_scan')
        self.assertEqual(gap([dict(current,market='Total')]), 'no_matching_spread_in_scan')
        for minutes in (-1,31):
            self.assertEqual(gap([current],minutes), 'no_recent_spread_scan')
        self.assertEqual(gap([current],sample=True), 'no_recent_spread_scan')

    def test_double_registration_and_unknown_alias_fail_closed(self):
        observe(self.db,[self.public,self.row],self.now)
        at = self.now+timedelta(minutes=20)
        for row in [self.public,self.row]:
            self.db.save('agent-validation-nba',row['eventId'],dict(row,registeredAt=at.isoformat(),protocol=PROTOCOL),at)
        self.assertEqual(report(self.db,'nba',self.tip)['ambiguousIdentity'],1)
        replay = cadence_replay(self.db,self.tip)['leagues']['nba']
        self.assertEqual(replay['registeredEvidence'],{'duplicateRegistration':1})
        observe(self.db,[dict(self.row,eventId='other')],at)
        self.assertEqual(cadence_replay(self.db,self.tip)['games'],0)

    def test_preview_groups_upcoming_starts_and_excludes_closed_or_registered_games(self):
        from backend.cadence_replay import next_windows
        games = [dict(self.row,eventId=str(i),home=f'Team {i}',
                      kickoff=(self.now+timedelta(minutes=m)).isoformat())
                 for i,m in enumerate([80,80,100,59,110,1441])]
        self.db.save('provider-events','nba',dict(events=games,source='The Odds API events',
                     providerCoverageOnly=True),self.now)
        self.db.save('agent-validation-nba','4',games[4],self.now)
        preview = next_windows(self.db,self.now)['leagues']
        self.assertEqual(preview['nfl']['listing'],'unavailable')
        nba = preview['nba']
        self.assertEqual(nba['alreadyRegistered'],1)
        self.assertEqual(nba['atRiskGames'],2)
        self.assertEqual(nba['target70SpreadCredits'],4)
        past, risk, on_time = nba['windows']
        self.assertTrue(past['windowClosed'])
        self.assertIsNone(risk['halfHourSlot'])
        self.assertEqual(on_time['halfHourSlot'],(self.now+timedelta(minutes=25)).isoformat())
        self.assertEqual(next_windows(self.db,self.now+timedelta(hours=13))['leagues']['nba']['windows'],[])

    def test_staging_dispatch_boundaries(self):
        from backend.cadence_replay import _latest_dispatch
        midnight = self.now.replace(hour=0,minute=0,second=0,microsecond=0)
        for minute, expected in [(24,-5),(25,25),(54,25),(55,55)]:
            self.assertEqual(_latest_dispatch(midnight+timedelta(minutes=minute,seconds=59)),
                             midnight+timedelta(minutes=expected))
