from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import unittest
from backend.legacy_schedule import _digest, _schedule_rows

NOW=datetime(2026,12,25,20,tzinfo=timezone.utc)

def fixtures(league='nba', count=1, excluded=0, age=1):
    r=defaultdict(list)
    at=(NOW-timedelta(hours=age)).isoformat()
    e={'eventId':league+':game','league':league,'sourceId':'game','home':'Home','away':'Away',
       'kickoff':(NOW+timedelta(hours=2)).isoformat()}
    src={'id':'official','url':'https://example.com/schedule'}
    slate={'league':league,'slateDate':'2026-12-25','observedAt':at,'source':src,
           'status':'complete','scheduledGames':count,'excludedGames':excluded}
    r['readmodel','events'].append({'event_id':e['eventId'],'identity':json.dumps(e)})
    r['readmodel','schedule_observations'].append({'event_id':e['eventId'],'observed_at':at,
         'source':json.dumps(src),'digest':_digest({'event':e,'observedAt':at,'source':src})})
    r['readmodel','slate_observations'].append({'league':league,'slate_date':'2026-12-25',
        'observed_at':at,'receipt':json.dumps(slate),
        'digest':_digest({'slate':slate,'fixtures':[e],'excluded':[]})})
    return r,e

class LegacyScheduleTests(unittest.TestCase):
    def test_all_leagues_no_market_or_forecast(self):
        for league in ('nfl','nba','ncaab'):
            r,e=fixtures(league)
            row,=_schedule_rows(r,league,NOW,[])
            self.assertEqual(row['eventId'],e['eventId'])
            self.assertTrue(row['scheduleOnly'])
            self.assertFalse(row['publishPicks'])
            self.assertIsNone(row['pick'])
            self.assertEqual(row['offers'],[])
    def test_expired_incomplete_or_bad_digest_never_used(self):
        for opts in ({'age':12},{'count':2},{'excluded':1},{'age':-1}):
            r,e=fixtures(**opts)
            self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
        r,e=fixtures();r['readmodel','schedule_observations'][0]['digest']='bad'
        self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
    def test_latest_incomplete_no_fallback(self):
        r,e=fixtures()
        old=r['readmodel','slate_observations'][0]
        later={**old,'observed_at':(NOW-timedelta(minutes=10)).isoformat()}
        slate=json.loads(later['receipt']);slate['status']='unavailable';slate['observedAt']=later['observed_at']
        later['receipt']=json.dumps(slate)
        r['readmodel','slate_observations'].append(later)
        self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
    def test_native_dedupe_requires_exact_verified_id(self):
        r,e=fixtures()
        r['odds-1330','identity'].append({'league':'nba','fixture':'game','provider':'book-id',
             'home':e['home'],'away':e['away'],'kickoff':e['kickoff']})
        native={**e,'eventId':'book-id'}
        self.assertEqual(_schedule_rows(r,'nba',NOW,[native]),[])
        native['kickoff']=(NOW+timedelta(hours=2,minutes=1)).isoformat()
        row,=_schedule_rows(r,'nba',NOW,[native])
        self.assertEqual(row['eventId'],e['eventId'])
        self.assertEqual(row['offers'],[])
        native={**e,'eventId':'unverified-other-id'}
        row,=_schedule_rows(r,'nba',NOW,[native])
        self.assertEqual(row['eventId'],e['eventId'])
