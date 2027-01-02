from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.providers import ProviderError, Providers
from backend.schedule_feed import PROVIDER, SPORTS, collect_one, parse, observed, source_url
from backend.store import Store

NOW=datetime(2026,12,26,16,tzinfo=timezone.utc)
DAY='2026-12-26'


def fixture(league='ncaab', day=DAY, team='Ohio State Buckeyes', eid='401234567'):
    tip=f'{day}T21:00:00Z'
    return json.dumps({'leagues':[{'slug':SPORTS[league].split('/')[-1]}], 'day':{'date':day}, 'events':[
        {'id':eid,'date':tip,'competitions':[{'date':tip,
          'status':{'type':{'state':'pre','name':'STATUS_SCHEDULED','completed':False}},
          'competitors':[{'homeAway':'home','team':{'displayName':team}},
                         {'homeAway':'away','team':{'displayName':'Michigan Wolverines'}}]}]}]}).encode()


class ScheduleFeedTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'test.sqlite')

    def test_college_name_variants_preserve_order_time_and_school(self):
        from backend.schedule_feed import same_fixture
        game = dict(home='Loyola (MD) Greyhounds', away='Boston Univ. Terriers', kickoff=NOW.isoformat())
        official = dict(game, home='Loyola Maryland Greyhounds', away='Boston University Terriers')
        self.assertTrue(same_fixture(game, official))
        self.assertFalse(same_fixture(game, dict(official, home='Loyola Chicago Ramblers')))
        self.assertFalse(same_fixture(game, dict(official, away='Boston College Eagles')))
        self.assertFalse(same_fixture(game, dict(official, home=official['away'], away=official['home'])))
        self.assertFalse(same_fixture(game, dict(official, kickoff=(NOW+timedelta(hours=1)).isoformat())))
        self.assertTrue(same_fixture(dict(game, home='Cleveland St Vikings', away='Wright St Raiders'),
                                     dict(game, home='Cleveland State Vikings', away='Wright State Raiders')))

    def test_privateers_alias_is_limited_to_the_verified_team(self):
        from backend.schedule_feed import same_fixture
        game = dict(home='Kansas Jayhawks', away='New Orleans Privateers', kickoff=NOW.isoformat())
        self.assertTrue(same_fixture(game, dict(game, away='LSU New Orleans Privateers')))
        self.assertFalse(same_fixture(game, dict(game, away='LSU Tigers')))
        self.assertFalse(same_fixture(game, dict(game, home='Kansas State Wildcats',away='LSU New Orleans Privateers')))
        self.assertFalse(same_fixture(game, dict(game, away='LSU New Orleans Privateers',
                                                kickoff=(NOW+timedelta(hours=1)).isoformat())))

    def test_scope_all_division_one_and_identity_for_all_leagues(self):
        self.assertIn('groups=50',source_url('ncaab',DAY))
        self.assertNotIn('groups=',source_url('nba',DAY))
        for league in SPORTS:
            row=parse(fixture(league),league,DAY)[0]
            self.assertEqual(row['eventId'],f'espn:{league}:401234567')
            self.assertEqual(row['home'],'Ohio State Buckeyes')

    def test_unverified_empty_wrong_league_and_duplicate_fail_closed(self):
        for raw in ({'leagues':[{'slug':'mens-college-basketball'}],'events':[]}, json.loads(fixture('nba'))):
            with self.assertRaises(ProviderError): parse(json.dumps(raw),'ncaab',DAY)
        raw=json.loads(fixture());raw['events'].append(raw['events'][0])
        with self.assertRaises(ProviderError): parse(json.dumps(raw),'ncaab',DAY)
        raw=json.loads(fixture());raw['events']=[]
        self.assertEqual(parse(json.dumps(raw),'ncaab',DAY),[])

    def test_collection_rotates_days_and_never_spends_odds_credits(self):
        calls=[]
        def transport(url):
            calls.append(url)
            day=url.split('dates=')[1][:8]; day=f'{day[:4]}-{day[4:6]}-{day[6:]}'
            return fixture(day=day),{}
        client=Providers(self.db, transport=transport, clock=lambda:NOW)
        self.assertEqual(collect_one(client,'ncaab')['day'],DAY)
        self.assertEqual(collect_one(client,'ncaab')['day'],'2026-12-27')
        self.assertEqual(len(calls),2)
        self.assertEqual(self.db.usage('odds',NOW)['dailyReservedCredits'],0)

    def test_schedule_only_and_exact_dedup_with_no_recommendation(self):
        client=Providers(self.db, transport=lambda url:(fixture(),{}),clock=lambda:NOW)
        collect_one(client,'ncaab')
        rows,coverage=observed(self.db,'ncaab',NOW)
        row=rows[0]
        self.assertEqual((row['scheduleOnly'], row['offers'], row['publishPicks']),(True,[],False))
        self.assertFalse(coverage['completeCoverageVerified'])
        match={**row,'eventId':'odds-id','kickoff':'2026-12-26T21:05:00Z'}
        rows,coverage=observed(self.db,'ncaab',NOW,[match]);self.assertEqual(rows,[]);self.assertEqual(coverage['matchedExisting'],1)
        rows,_=observed(self.db,'ncaab',NOW,[{**match,'home':'Michigan Wolverines','away':'Ohio State Buckeyes'}]);self.assertEqual(len(rows),1)
        self.assertEqual(observed(self.db,'ncaab',NOW+timedelta(hours=12))[0],[])

    def test_slate_and_game_detail_show_independent_fixture_without_market(self):
        from backend.research_view import slate, slate_summary, game
        from unittest.mock import patch
        client=Providers(self.db, transport=lambda url:(fixture(),{}),clock=lambda:NOW)
        collect_one(client,'ncaab')
        with patch.dict('os.environ',{'JUJU_SAMPLE_DATA':'0'}):
            group=slate(self.db,'ncaab',NOW)['leagues']['ncaab']
            row=group['games'][0]
            detail=game(self.db,'ncaab',row['eventId'],NOW)
        self.assertEqual(group['scheduleOnlyCount'],1)
        self.assertEqual(group['scheduleCoverage']['observedDays'],[DAY])
        self.assertEqual(row,detail)
        compact = slate_summary(self.db,'ncaab',NOW)['leagues']['ncaab']
        self.assertEqual(compact['games'][0]['eventId'],row['eventId'])
        self.assertEqual(compact['scheduleCoverage']['observedDays'],[DAY])
        self.assertFalse(detail['recommendationsEnabled'])
        self.assertIsNone(self.db.latest('agent-decision','ncaab'))

    def test_official_nba_source_reuses_existing_verified_snapshot(self):
        from backend.schedule_feed import NBA_SOURCE
        game={'gameId':'0022601216','home':'CHA','away':'NYK',
              'tip':'2026-12-26T21:00:00+00:00','status':1}
        self.db.save('nba-official-schedule',DAY,{'games':[game]},NOW)
        rows,coverage=observed(self.db,'nba',NOW)
        self.assertEqual(coverage['source'],NBA_SOURCE)
        self.assertEqual(coverage['observedDays'],[DAY])
        self.assertEqual(rows[0]['home'],'Charlotte Hornets')
        self.assertEqual(rows[0]['away'],'New York Knicks')
        self.assertTrue(rows[0]['scheduleOnly'])
        client=Providers(self.db,transport=lambda _:self.fail('No network needed'),clock=lambda:NOW)
        self.assertEqual(collect_one(client,'nba')['scheduled'],1)
        market={**rows[0],'eventId':'odds-id'}
        self.assertEqual(observed(self.db,'nba',NOW,[market])[0],[])

    def test_diagnostics_distinguish_schema_and_http_without_leaking_url(self):
        from backend.schedule_feed import failure_reason
        with self.assertRaises(ProviderError) as caught:
            parse(fixture('nba'),'ncaab',DAY)
        self.assertEqual(failure_reason(caught.exception),'league_mismatch')
        self.assertEqual(failure_reason(ProviderError('Provider returned HTTP 403; check access, plan coverage, and quota.')),'http_403')
        self.assertEqual(failure_reason(ProviderError('https://example.com/?key=secret')),'transport_or_source_unavailable')

    def test_failures_leave_old_observation_and_rotate(self):
        def fail(_): raise ProviderError('offline')
        client=Providers(self.db,transport=fail,clock=lambda:NOW)
        with self.assertRaises(ProviderError):collect_one(client,'ncaab')
        with self.assertRaises(ProviderError):collect_one(client,'ncaab')
        self.assertTrue(self.db.latest(PROVIDER+'-attempt','ncaab:2026-12-27'))
        self.assertEqual(observed(self.db,'ncaab',NOW)[1]['observedDays'],[])

    def test_only_explicit_unique_pregame_site_with_matching_teams(self):
        from backend.schedule_feed import court, collect_sites
        raw=json.loads(fixture(team='Oklahoma State Cowboys'))
        game={'league':'ncaab','home':'Oklahoma St Cowboys','away':'Michigan Wolverines',
              'kickoff':'2026-12-26T21:00:00Z'}
        def save(flag):
            raw['events'][0]['competitions'][0]['neutralSite']=flag
            self.db.save('basketball-sites','ncaab:'+DAY,dict(games=parse(json.dumps(raw),'ncaab',DAY),
                         sourceUrl=source_url('ncaab',DAY)),NOW)
        for flag in (None, 'false',0,1):
            save(flag)
            self.assertIsNone(court(self.db,game,NOW))
        save(False)
        self.assertEqual(court(self.db,game,NOW)['site'],'home')
        self.assertIsNone(court(self.db,dict(game,away='Other'),NOW))
        self.assertIsNone(court(self.db,dict(game,kickoff=DAY+'T21:20:00Z'),NOW))
        self.assertIsNone(court(self.db,game,NOW-timedelta(seconds=1)))
        save(True)
        self.assertEqual(court(self.db,game,NOW)['site'],'neutral')
        raw['events'].append(dict(raw['events'][0],id='99999'))
        save(True)
        self.assertIsNone(court(self.db,game,NOW))
        client=Providers(self.db,transport=lambda _:self.fail('duplicate request'),clock=lambda:NOW)
        self.assertEqual(collect_sites(client,'ncaab'),'cached')

    def test_college_discovery_reuses_one_request_without_refreshing_evidence(self):
        from backend.schedule_feed import collect_sites, court
        raw = json.loads(fixture())
        raw['events'][0]['competitions'][0]['neutralSite'] = False
        client = Providers(self.db, transport=lambda _: (json.dumps(raw).encode(), {}), clock=lambda: NOW)
        collect_one(client, 'ncaab')
        client.transport = lambda _: self.fail('duplicate request')
        client.clock = lambda: NOW + timedelta(minutes=30)
        self.assertEqual(collect_sites(client, 'ncaab'), 'observed')
        game = dict(parse(json.dumps(raw), 'ncaab', DAY)[0], league='ncaab')
        self.assertEqual(court(self.db, game, NOW)['observedAt'], NOW.isoformat())
        self.assertIsNone(court(self.db, game, NOW-timedelta(seconds=1)))
        self.assertIsNone(court(self.db, game, NOW+timedelta(hours=12)))

    def test_expired_discovery_cannot_replace_live_request(self):
        from backend.schedule_feed import collect_sites
        client = Providers(self.db, transport=lambda _: (fixture(), {}), clock=lambda: NOW)
        collect_one(client, 'ncaab')
        client.clock = lambda: NOW+timedelta(hours=3)
        def offline(_):
            raise ProviderError('unavailable')
        client.transport = offline
        with self.assertRaises(ProviderError):
            collect_sites(client, 'ncaab')
        self.assertIsNone(self.db.latest('basketball-sites', 'ncaab:'+DAY))


class CollegeVenueIdentityTests(TestCase):
    def test_full_labels_match_only_the_same_game_in_the_verified_window(self):
        from backend.schedule_feed import same_fixture
        for old,new in [("Gardner-Webb Runnin' Bulldogs","Gardner-Webb Bulldogs"),
                        ('Appalachian St Mountaineers','App State Mountaineers'),
                        ('Georgia St Panthers','Georgia State Panthers'),
                        ("Florida Int'l Golden Panthers",'Florida International Panthers'),
                        ('Long Beach St 49ers','Long Beach State Beach'),
                        ('Sam Houston St Bearkats','Sam Houston Bearkats'),
                        ('CSU Northridge Matadors','Cal State Northridge Matadors')]:
            game = dict(home=old,away='Portland St Vikings',kickoff=NOW.isoformat())
            other = dict(game,home=new,away='Portland State Vikings')
            self.assertTrue(same_fixture(game,other))
            for changed in (dict(home='Georgia Bulldogs'),dict(away='Portland Pilots'),
                            dict(kickoff=(NOW+timedelta(hours=1)).isoformat()),
                            dict(home=other['away'],away=new)):
                self.assertFalse(same_fixture(game,dict(other,**changed)))
