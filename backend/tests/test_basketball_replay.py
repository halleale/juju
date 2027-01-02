from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.basketball_replay import replay, summary


class ReplayTests(TestCase):
    def setUp(self):
        tip = datetime(2026,12,26,18,tzinfo=timezone.utc)
        at = tip-timedelta(minutes=65)
        def quote(side, line):
            return dict(league='nba',eventId='a',home='Home',away='Away',kickoff=tip.isoformat(),
                        bookKey='draftkings',selection=side,market='Spread',odds=-110,line=line,
                        timestampScope='market',providerUpdatedAt=at.isoformat())
        self.scan = dict(at=at.isoformat(), quotes=[quote('Home',-2.5),quote('Away',2.5)])
        self.games = [dict(eventId='espn:nba:'+str(i),home='Home',away='Away',
                           kickoff=(tip-timedelta(days=i)).isoformat(),homeScore=100,awayScore=90,
                           neutral=False) for i in range(26)]

    def test_first_valid_pair_only_and_no_future_information(self):
        result = replay('nba',[self.scan,self.scan],self.games)
        self.assertEqual(result['allEvaluations']['games'],1)
        self.assertFalse(result['recommendationsEnabled'])
        self.games[0]['homeScore'] = 70
        self.games[1]['homeScore'] = 70  # previous game less than 24 hours before scan
        changed = replay('nba',[self.scan],self.games)
        self.assertEqual(result['rows'][0]['offer'],changed['rows'][0]['offer'])
        self.assertNotEqual(result['rows'][0]['outcome'],changed['rows'][0]['outcome'])

    def test_duplicate_fixture_or_missing_side_is_held(self):
        second = dict(self.scan,quotes=[dict(q,eventId='b') for q in self.scan['quotes']])
        self.assertEqual(replay('nba',[self.scan,second],self.games)['skipped'],{'duplicate_fixture':2})
        self.scan['quotes'].pop()
        self.assertEqual(replay('nba',[self.scan],self.games)['skipped'],{'no_valid_pair':1})

    def test_reject_sample_and_late_quotes(self):
        self.assertEqual(replay('nba',[dict(self.scan,sample=True)],self.games)['candidates'],0)
        self.scan['at'] = self.games[0]['kickoff']
        self.assertEqual(replay('nba',[self.scan],self.games)['candidates'],0)

    def test_push_does_not_change_probability_scores(self):
        result = summary([dict(date='2026-12-26', outcome='push')])
        self.assertEqual(result['pushes'],1)
        self.assertIsNone(result['brier'])
