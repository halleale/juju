from unittest import TestCase
from backend.nfl_shadow import complete_pairs


class ShadowPairTests(TestCase):
    def test_reject_unpaired_and_unreasonably_priced_quotes(self):
        home=dict(bookKey='draftkings',selection='Home',line=-3,odds=-110)
        away=dict(bookKey='draftkings',selection='Away',line=3,odds=-110)
        self.assertEqual(set(complete_pairs([home,away])),{'draftkings'})
        for other in ({**away,'bookKey':'fanduel'},{**away,'line':3.5},{**away,'odds':-500}):
            self.assertFalse(complete_pairs([home,other]))

    def test_research_priority_is_named_qb_then_source_gaps(self):
        from backend.nfl_shadow import next_check
        r={'home':'Home','away':'Away','evidence':[]}
        self.assertEqual(next_check(r)['teams'],['Away','Home'])
        e={'kind':'availability','position':'QB','status':'Questionable','player':'QB Example','team':'Away'}
        q=next_check({**r,'evidence':[e],'moves':[{'kind':'spread'}]})
        self.assertEqual((q['kind'],q['player']),('confirm_quarterback','QB Example'))
        self.assertNotIn('cover',q['detail'])

    def test_read_only_research_preserves_rows_when_stats_fetch_fails(self):
        from datetime import datetime, timezone
        from unittest.mock import Mock,patch
        from backend.nfl_shadow import research_rows
        from backend.providers import ProviderError
        now=datetime(2026,12,13,14,tzinfo=timezone.utc)
        fake=Mock(clock=lambda:now)
        fake.store.recent.return_value=[]
        home={'bookKey':'fanduel','selection':'Home','line':-3,'odds':-110}
        away={'bookKey':'fanduel','selection':'Away','line':3,'odds':-110}
        row={'home':'Home','away':'Away','kickoff':'2026-12-13T18:00:00Z','offers':[home,away],
             'evidence':[],'coverProbability':None}
        with patch('backend.nfl_shadow.decisions',return_value=[row]), \
             patch('backend.nfl_shadow.fetch_matchup_stats',side_effect=ProviderError('Unavailable')):
            out,status=research_rows(fake,now.date(),{'snapshotId':1})
        self.assertEqual(status,'unavailable')
        self.assertEqual(out[0]['offers'],[home,away])
        self.assertNotIn('nflMatchupStats',out[0])
        self.assertIsNone(out[0]['coverProbability'])
        fake.odds.assert_not_called()
