from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.card_brief import card_brief, spread_index
from backend.research_view import game, slate_summary
from backend.store import Store


class CardBriefTests(TestCase):
    def setUp(self):
        self.now = datetime(2026,12,28,22,tzinfo=timezone.utc)
        self.at = self.now.isoformat()
        self.old = (self.now-timedelta(minutes=32)).isoformat()
        self.ids = dict(league='ncaab',eventId='x',home='Home',away='Away',
                        kickoff=(self.now+timedelta(minutes=55)).isoformat())
        self.offer = dict(self.ids,bookKey='fanduel',selection='Home',odds=-110,line=-2,
                          capturedAt=self.old,providerUpdatedAt=self.old,privateField='not public')
        self.row = dict(self.ids,savedAt=self.old,offers=[self.offer],decisionKey='1:x',
                        moves=[],gaps=[],evidence=[],sourceUrl='https://example.org')
        self.quote = dict(self.offer,ingestedAt=self.at,providerUpdatedAt=self.at,
                          timestampScope='market',market='Spread',line=-3.5)
        self.report = dict(self.ids,state='live',researchedAt=self.at,line=-3.5,
                           verification='ai_summary_not_independently_verified',sources=['https://example.org'],
                           matchup=[dict(detail='The home side played yesterday.',sourceUrl='https://example.org')])

    def brief(self, quotes, report=None, **changes):
        index = spread_index(dict(ingestedAt=self.at,data={'quotes':quotes}),self.now)
        return card_brief(dict(self.row,**changes),report,index,self.now)

    def test_spread_and_price_changes_are_distinct(self):
        move = self.brief([self.quote])['move']
        self.assertEqual(move['kind'],'spread')
        self.assertEqual(move['original']['line'],-2)
        self.assertEqual(move['observed']['line'],-3.5)
        self.assertNotIn('privateField',str(move))
        self.assertIn('fewer',move['meaning'])
        price = self.brief([dict(self.quote,line=-2,odds=110)])['move']
        self.assertEqual(price['kind'],'price')
        self.assertIn('rose',price['meaning'])
        self.assertIsNone(self.brief([dict(self.quote,line=-2,odds=-111)]))

    def test_no_cross_book_stale_or_ambiguous_moves(self):
        for bad in (dict(bookKey='draftkings'),dict(home='Other'),dict(league='nba'),
                    dict(providerUpdatedAt=self.old),dict(ingestedAt=self.old),dict(timestampScope='book'),
                    dict(line=True),dict(line=1.2),dict(odds=0),dict(selection='Away')):
            with self.subTest(bad=bad):
                self.assertIsNone(self.brief([dict(self.quote,**bad)]))
        self.assertIsNone(self.brief([self.quote,self.quote]))
        self.assertIsNone(self.brief([self.quote],offers=[self.offer,self.offer]))
        index = spread_index(dict(ingestedAt=self.at,data={'quotes':[self.quote]}),self.now+timedelta(hours=2))
        self.assertIsNone(card_brief(self.row,None,index,self.now))

    def test_only_recent_matching_linked_reports_are_featured(self):
        self.assertEqual(self.brief([],self.report)['web']['detail'],'The home side played yesterday.')
        for bad in (dict(verification=None), dict(away='Other'), dict(sources=[]), dict(state='stale'),
                    dict(researchedAt=(self.now-timedelta(hours=4)).isoformat()),
                    dict(researchedAt=(self.now+timedelta(minutes=2)).isoformat())):
            self.assertIsNone(self.brief([],dict(self.report,**bad)))
        self.assertIsNone(self.brief([self.quote],dict(self.report,line=-2))['web'])
        self.assertIsNone(self.brief([self.quote],self.report,scheduleOnly=True))
        self.assertIsNone(self.brief([self.quote],self.report,sample=True))

    def test_worker_counts_only_visible_web_notes_and_preserves_feed_status(self):
        from backend.worker import _refresh_coverage
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp)/'coverage.sqlite')
            db.save('agent-decision','ncaab',self.row,self.now-timedelta(minutes=30))
            db.save('odds','ncaab:spreads',dict(quotes=[self.quote]),self.now)
            counts = {'marketSnapshotStatus':'refresh_failed'}
            receipt = {'leagues':{'ncaab':{'coverage':counts}}}
            for report, expected in [(self.report,1), (dict(self.report,away='Changed'),0),
                                     (dict(self.report,line=-2),0), (dict(self.report,sources=[]),0)]:
                db.save('web-research','ncaab:x',report,self.now)
                _refresh_coverage(db, receipt, self.now)
                summary = slate_summary(db,'ncaab',self.now)['leagues']['ncaab']['coverage']
                for result in (counts, summary):
                    self.assertEqual(result['withLinkedResearch'],expected)
                    self.assertEqual(result['withVerifiedContext'],0)
                    self.assertEqual(result['marketOnly'],1-expected)
                self.assertEqual(counts['marketSnapshotStatus'],'refresh_failed')

    def test_gap_explanations_are_match_specific(self):
        from backend.research_view import _research_gap
        index = spread_index(dict(ingestedAt=self.at,data={'quotes':[self.quote]}),self.now)
        missing = dict(self.report,state='unavailable',reason='research_missing_native_citations')
        self.assertEqual(_research_gap(self.row,missing,index,self.now),'sources')
        self.assertIsNone(_research_gap(self.row,dict(missing,away='Other'),index,self.now))
        self.assertEqual(_research_gap(self.row,dict(self.report,line=-3),index,self.now),'line_changed')
        self.assertIsNone(_research_gap(self.row,self.report,index,self.now))

    def test_summary_and_detail_match_without_paid_calls(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ',{},clear=True):
            db = Store(Path(tmp)/'card.sqlite')
            db.save('agent-decision','ncaab',self.row,self.now-timedelta(minutes=30))
            db.save('odds','ncaab:spreads',dict(quotes=[self.quote]),self.now)
            db.save('web-research','ncaab:x',self.report,self.now)
            with db.read_scope(), patch('backend.ai_budget.execute',side_effect=AssertionError('unexpected provider')):
                summary = slate_summary(db,'ncaab',self.now)['leagues']['ncaab']['games'][0]
                detail = game(db,'ncaab','x',self.now)
            self.assertEqual(summary['brief'],detail['brief'])
            self.assertIsNotNone(summary['brief']['web'])
            self.assertIsNotNone(summary['brief']['move'])
            self.assertNotIn('privateField',str(summary))
            self.assertFalse(summary['publishPicks'])

    def test_consensus_uses_matching_quotes_and_rejects_mixed_clock_batches(self):
        from backend.card_brief import research_line
        quote = dict(self.quote,provider='The Odds API')
        another = dict(quote,bookKey='draftkings',line=-4.5)
        def index(other):
            return spread_index(dict(ingestedAt=(self.now+timedelta(milliseconds=12)).isoformat(),
                                     data={'quotes':[quote,other]}),self.now+timedelta(minutes=1))
        self.assertEqual(research_line(self.row,index(another)),-4)
        self.assertIsNone(research_line(self.row,index(dict(another,ingestedAt=self.old))))
        self.assertIsNone(research_line(self.row,index(dict(another,home='Other'))))

    def test_legacy_note_uses_prior_scan_only_and_later_line_move_still_expires_it(self):
        from backend.card_brief import report_baseline
        from backend.web_research import needs_refresh
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp)/'market.sqlite')
            db.save('odds','ncaab:spreads',dict(quotes=[dict(self.quote,provider='The Odds API')]),
                    self.now+timedelta(milliseconds=12))
            checked = self.now+timedelta(seconds=35)
            report = dict(self.report,line=-2,researchedAt=checked.isoformat(),
                          researchConfidence='source_linked_ai_report_not_model_forecast')
            later = self.now+timedelta(minutes=2)
            db.save('odds','ncaab:spreads',dict(quotes=[dict(self.quote,line=-4,ingestedAt=later.isoformat())]),later)
            with db.read_scope():
                recovered = report_baseline(db,self.row,report,later)
                self.assertEqual(recovered['referenceLine'],-3.5)
                self.assertFalse(needs_refresh(recovered,later,-3.5))
                self.assertTrue(needs_refresh(recovered,later,-4))
                self.assertEqual(recovered['line'],-2)
                self.assertNotIn('referenceLine',report)
                new = dict(report,marketObservedAt=self.at)
                self.assertEqual(report_baseline(db,self.row,new,later),new)
