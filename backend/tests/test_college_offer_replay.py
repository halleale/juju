from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.college_offer_replay import qualifying_offer_pairs

TIP=datetime(2026,12,13,22,tzinfo=timezone.utc)


def scan(mins, *, offset=1, book='draftkings', line=-4.5, tip=TIP):
    captured=TIP-timedelta(minutes=mins)
    q=dict(eventId='test',league='ncaab',bookKey=book,kickoff=tip.isoformat(),market='Spread',
           home='H',away='A',timestampScope='market',
           providerUpdatedAt=(captured-timedelta(minutes=offset)).isoformat())
    return {'ingestedAt':captured.isoformat(),'data':{'quotes':[
        dict(q,selection='H',line=line,odds=-110),dict(q,selection='A',line=-line,odds=-110)]}}


class CollegeOfferReplayTests(TestCase):
    def test_fixed_cutoff_uses_latest_valid_same_book_pair(self):
        summary, offers=qualifying_offer_pairs([scan(61,line=-4),scan(65,line=-3),scan(59,line=-5)])
        self.assertEqual(summary['qualifyingEvents'],1)
        self.assertEqual(offers[0]['homeSpread'],-4)
        self.assertEqual(offers[0]['awaySpread'],4)
        self.assertAlmostEqual(offers[0]['marketHomeConditionalNoPush'],.5)
        self.assertFalse(summary['recommendationsEnabled'])

    def test_missing_other_side_old_and_stale_quotes_do_not_qualify(self):
        single=scan(62)
        single['data']['quotes'].pop()
        for batch in ([single,scan(62,book='fanduel',offset=7)],[scan(76)]):
            summary, rows=qualifying_offer_pairs(batch)
            self.assertEqual(summary['skippedEvents'],1)
            self.assertFalse(rows)

    def test_changed_identity_or_conflicting_snapshot_is_rejected(self):
        for batch in ([scan(61),scan(62,tip=TIP+timedelta(minutes=15))],[scan(61),scan(61,line=-9)]):
            self.assertFalse(qualifying_offer_pairs(batch)[1])
