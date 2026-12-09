import tempfile
import unittest
from datetime import timedelta

from backend.analysis import analysis
from backend.evidence import evidence, ingest
from backend.providers import timestamp
from backend.store import Store
from backend.weather import lookup, speed_at

N=timestamp('2026-12-10T17:00:00Z')
K=N+timedelta(minutes=40)
T=N-timedelta(minutes=1)
BOOKS=['draftkings','fanduel','betmgm']


def q(book, at=N, point=43.5, odds=-110, side='Under', market='Total'):
    return {'eventId':'x','home':'H','away':'A','selection':side,'line':point,'odds':odds,'bookKey':book,
            'book':book,'kickoff':K.isoformat(),'providerUpdatedAt':at.isoformat(),'timestampScope':'market','market':market}


def snap(at, rows):
    return {'ingestedAt':at.isoformat(),'data':{'quotes':rows}}


class ResearchTests(unittest.TestCase):
    def test_totals_comparison_requires_two_actual_peer_moves_and_no_worse_price(self):
        before=snap(T,[q(b,T) for b in BOOKS])
        after=snap(N,[q(BOOKS[0]),q(BOOKS[1],point=42.5),q(BOOKS[2],point=41.5)])
        offer=analysis([after,before],'x',N,[])['offers'][0]
        self.assertEqual([p['line'] for p in offer['lag']],[42.5,41.5])
        self.assertEqual(len(offer['history']),2)
        self.assertIsNone(offer['marketProbability'])
        after['data']['quotes'][0]['odds']=-115
        self.assertEqual(analysis([after,before],'x',N,[])['offers'][0]['lag'],[])
        after['data']['quotes'][0]['odds']=-110
        after['data']['quotes'][2]['providerUpdatedAt']=(T-timedelta(minutes=2)).isoformat()
        self.assertEqual(analysis([after,before],'x',N,[])['offers'][0]['lag'],[])
        self.assertEqual(analysis([after,before],'x',K,[])['offers'],[])

    def test_market_estimate_requires_exact_coherent_two_sided_prices_at_two_other_books(self):
        rows=[q(BOOKS[0],odds=-105)]
        for book in BOOKS[1:]:
            rows.extend([q(book,odds=-130),q(book,odds=110,side='Over')])
        offer=analysis([snap(N,rows)],'x',N,[])['offers'][0]
        self.assertEqual(len(offer['references']),2)
        self.assertGreater(offer['marketProbability'],.5)
        self.assertNotAlmostEqual(offer['marketProbability'],offer['breakEven'])
        rows[-1]['line']=44.5
        self.assertIsNone(analysis([snap(N,rows)],'x',N,[])['offers'][0]['marketProbability'])
        for r in rows:r['line']=43
        self.assertIsNone(analysis([snap(N,rows)],'x',N,[])['offers'][0]['marketProbability'])

    def test_evidence_is_expiring_and_scope_bound(self):
        rest={'kind':'rest','url':'https://www.nba.com/schedule','observedAt':T.isoformat(),'validThrough':K.isoformat(),'homeHours':23,'awayHours':47}
        with tempfile.TemporaryDirectory() as d:
            db=Store(d+'/test.sqlite')
            db.save('odds','nba:totals',{'quotes':[q(BOOKS[0])]},N)
            ingest(db,'nba','x',[rest],N)
            notes=db.latest('verified-context','nba:x')['data']['entries']
            self.assertIn('47h',notes[0]['detail'])
            self.assertIsNone(db.latest('verified-context','ncaab:x'))
            short={**notes[0],'validThrough':N.isoformat()}
            self.assertEqual(analysis([snap(N,[q(BOOKS[0])])],'x',N,[short])['contexts'],[])
            with self.assertRaises(ValueError):
                ingest(db,'nba','x',[{**rest,'url':'https://nba.com.evil.invalid/'}],N)
            with self.assertRaises(ValueError):
                ingest(db,'nba','x',[{**rest,'kind':'splits','team':'H','market':'totals'}],N)

    def test_kickoff_wind_needs_both_values_and_verified_exposure(self):
        import json
        vals=lambda v:{'uom':'wmoUnit:km_h-1','values':[{'validTime':N.isoformat()+'/PT1H','value':v}]}
        responses=[{'forecastGridData':'https://api.weather.gov/gridpoints/BOX/70,70'},
                   {'updateTime':T.isoformat(),'windSpeed':vals(32),'windGust':vals(48)}]
        transport=lambda *args:(json.dumps({'properties':responses.pop(0)}).encode(),{})
        cfg={'latitude':42.09,'longitude':-71.26,'roof':'outdoor','roofUrl':'https://www.patriots.com/'}
        w=lookup(cfg,K,N,transport)
        row=evidence(w,('A','H'),'nfl',K,N)
        self.assertIn('29.8 mph',row['detail'])
        with self.assertRaises(ValueError):
            speed_at(vals(None),K)
        with self.assertRaises(ValueError):
            lookup({**cfg,'roof':'unknown'},K,N,transport)

    def test_live_totals_cache_target_and_route_do_not_overwrite_spreads(self):
        import json, os
        from backend.api import slate
        from backend.providers import Providers
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit
        calls=[]
        def transport(url):
            market=parse_qs(urlsplit(url).query)['markets'][0]
            calls.append(market)
            return json.dumps([{'id':'x','sport_key':'basketball_nba','commence_time':K.isoformat(),
                'home_team':'H','away_team':'A','bookmakers':[{'key':'fanduel','markets':[{'key':market,
                    'last_update':T.isoformat(),'outcomes':[{'name':'H' if market=='spreads' else 'Under',
                      'price':-110,'point':3.5 if market=='spreads' else 43.5}]}]}]}]).encode(), {}
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{'ODDS_API_KEY':'fixture','RESEARCH_DB_PATH':d+'/test.sqlite'}):
            db=Store(d+'/test.sqlite')
            client=Providers(db,transport,lambda:N)
            client.odds('nba','spreads')
            client.odds('nba','totals')
            client.odds('nba','totals')
            with patch('backend.api.utcnow',return_value=N):
                self.assertEqual(slate('nba','totals')['quotes'][0]['line'],43.5)
                self.assertEqual(slate('nba','spreads')['quotes'][0]['line'],3.5)
            self.assertEqual(calls,['spreads','totals'])
            self.assertEqual(db.usage('odds',N)['dailyReservedCredits'],2)

    def test_holdout_survives_fresh_unchanged_scan_and_drops_on_price_change(self):
        from backend.analysis import holdouts
        start=snap(T,[q(b,T) for b in BOOKS])
        middle=snap(N,[q(BOOKS[0]),q(BOOKS[1],point=42.5),q(BOOKS[2],point=41.5)])
        later=N+timedelta(seconds=35)
        current=snap(later,[q(BOOKS[0],later),q(BOOKS[1],later,42.5),q(BOOKS[2],later,41.5)])
        self.assertEqual(len(holdouts([current,middle,start],later)),1)
        self.assertEqual(len(analysis([current,middle,start],'x',later,[])['offers'][0]['lag']),2)
        current['data']['quotes'][0]['odds']=-115
        self.assertEqual(holdouts([current,middle,start],later),[])
        self.assertEqual(holdouts([middle,start],N+timedelta(minutes=3)),[])

    def test_game_links_are_exact_https_game_routes_only(self):
        from backend.booklinks import game_link
        ok='https://sportsbook.draftkings.com/event/celtics-knicks/1823456'
        self.assertEqual(game_link('draftkings',ok),ok)
        for bad in (ok+'?addToBetSlip=1',ok.replace('https','http'),ok.replace('.com/','.com.evil.invalid/'),
                    'https://sportsbook.draftkings.com/betslip/888',ok.replace('/event/','/event/%2F'),
                    'https://sportsbook.fanduel.com/basketball/nba/celtics-1222'):
            self.assertIsNone(game_link('draftkings',bad))
