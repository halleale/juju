import unittest
import json
from datetime import datetime, timezone, timedelta

from backend.team_history import parse_nfl_csv, parse_basketball_csv, team_history, build_packet, parse_basketball_json

NOW=datetime(2026,12,27,23,tzinfo=timezone.utc)
REV='a'*40
HEADER='game_id,season,game_type,gameday,gametime,away_team,away_score,home_team,home_score\n'
URL=f'https://github.com/nflverse/nfldata/blob/{REV}/data/games.csv'


class HistoryStore:
    def __init__(self, packets=None, finals=None):
        self.packets=packets or []
        self.finals=finals or []
    def recent(self, provider, target, limit):
        return (self.packets if provider=='team-results-history' else self.finals)[:limit]


def item(data, at=NOW):
    return {'data':data,'ingestedAt':at.isoformat()}


class TeamHistoryTests(unittest.TestCase):
    def test_nfl_csv_only_completed_regular_season_and_exact_identity(self):
        raw=HEADER+(
            '2026_01_BUF_NYJ,2026,REG,2026-09-10,13:00,BUF,24,NYJ,17\n'
            '2026_02_NYJ_BUF,2026,REG,2026-09-17,13:00,NYJ,0,BUF,7\n'
            '2026_03_BUF_NYJ,2026,REG,2026-09-24,13:00,BUF,,NYJ,\n'
            '2026_18_BUF_NYJ,2026,REG,2026-12-27,21:00,BUF,21,NYJ,17\n')
        packet=parse_nfl_csv(raw,2026,REV,NOW)
        self.assertEqual(len(packet['results']),2)
        self.assertEqual(packet['results'][0]['away'],'Buffalo Bills')
        self.assertEqual(packet['results'][1]['awayScore'],0)
        self.assertEqual(packet['sourceUrl'],URL)
        with self.assertRaises(ValueError):
            parse_nfl_csv(raw.replace('2026_01_BUF_NYJ','2026_01_MIA_NYJ'),2026,REV,NOW)

    def test_team_history_excludes_future_and_never_mixes_sources(self):
        r={'eventId':'a','home':'New York Jets','away':'Buffalo Bills','kickoff':'2026-09-10T17:00:00Z','homeScore':17,'awayScore':24}
        packet=build_packet([r,r], 'nfl',2026,URL,REV,NOW)
        game={'league':'nfl','home':'Buffalo Bills','away':'New York Jets','kickoff':'2026-12-28T18:00:00Z'}
        d=team_history(HistoryStore([item(packet)],[item({'results':[r]})]),game,NOW)
        self.assertEqual(d['source'],'nflverse')
        self.assertFalse(d['coverageComplete'])
        self.assertEqual(d['teams']['home']['games'][0]['points'],24)
        self.assertEqual(d['teams']['away']['games'][0]['allowed'],24)
        self.assertEqual(d['teams']['home']['totalSaved'],1)
        self.assertEqual(team_history(HistoryStore([item(packet)]),{**game,'kickoff':'2026-12-26T18:00:00Z'},NOW)['state'],'unavailable')
        self.assertEqual(team_history(HistoryStore([item(packet)]),{**game,'sample':True},NOW)['state'],'unavailable')
        with self.assertRaises(ValueError):
            build_packet([r,{**r,'homeScore':18}],'nfl',2026,URL,REV,NOW)

    def test_basketball_export_and_saved_finals_conflicts(self):
        raw='eventId,home,away,kickoff,homeScore,awayScore,status\n1,Boston Celtics,New York Knicks,2026-12-20T00:00:00Z,120,110,final\n2,Boston Celtics,New York Knicks,2026-12-21T00:00:00Z,100,99,in_progress\n'
        p=parse_basketball_csv(raw,'nba',2026,NOW)
        self.assertEqual(len(p['results']),1)
        r={**p['results'][0],'providerUpdatedAt':'2026-12-20T03:00:00Z'}
        game={'league':'nba','home':'Boston Celtics','away':'New York Knicks','kickoff':'2026-12-28T18:00:00Z'}
        d=team_history(HistoryStore(finals=[item({'results':[r,r]})]),game,NOW)
        self.assertEqual(d['teams']['home']['totalSaved'],1)
        self.assertEqual(d['teams']['away']['games'][0]['points'],110)
        conflict=team_history(HistoryStore(finals=[item({'results':[r,{**r,'homeScore':121}]})]),game,NOW)
        self.assertEqual(conflict['state'],'unavailable')
        self.assertEqual(team_history(HistoryStore(finals=[item({'sample':True,'results':[r]})]),game,NOW)['state'],'unavailable')
        ncaa=raw.replace('Boston Celtics','Duke Blue Devils').replace('New York Knicks','North Carolina Tar Heels')
        self.assertEqual(parse_basketball_csv(ncaa,'ncaab',2026,NOW)['league'],'ncaab')

    def test_historical_market_lines_sign_push_and_missing(self):
        raw=HEADER.strip()+',spread_line,total_line\n'+(
            '2026_01_BUF_NYJ,2026,REG,2026-09-10,13:00,BUF,21,NYJ,24,3,45\n'
            '2026_02_NYJ_BUF,2026,REG,2026-09-17,13:00,NYJ,10,BUF,21,-2.5,30.5\n'
            '2026_03_BUF_NYJ,2026,REG,2026-09-24,13:00,BUF,14,NYJ,21,,NaN\n')
        p=parse_nfl_csv(raw,2026,REV,NOW)
        game={'league':'nfl','home':'Buffalo Bills','away':'New York Jets','kickoff':'2026-12-28T18:00:00Z'}
        h=team_history(HistoryStore([item(p)]),game,NOW)
        home=h['teams']['home']['games']
        away=h['teams']['away']['games']
        self.assertNotIn('ats',home[0])
        self.assertNotIn('totalResult',home[0])
        self.assertEqual((home[1]['historicalSpread'],home[1]['ats'],home[1]['totalResult']),(2.5,'cover','over'))
        self.assertEqual((away[1]['historicalSpread'],away[1]['ats']),(-2.5,'loss'))
        self.assertEqual((home[2]['ats'],home[2]['totalResult']),('push','push'))
        with self.assertRaises(ValueError):
            build_packet([{**p['results'][0],'homeSpread':float('inf')}],'nfl',2026,URL,REV,NOW)

    def test_provider_exports_require_reviewed_identities_and_complete_pages(self):
        mapping=json.dumps({'1':{'sourceName':'Boston Celtics','jujuName':'Boston Celtics'},'2':{'sourceName':'New York Knicks','jujuName':'New York Knicks'}})
        nba={'id':123,'season':2026,'status_state':'final','postseason':False,'postponed':False,'datetime':'2026-12-20T00:00:00Z','home_team':{'id':1,'full_name':'Boston Celtics'},'visitor_team':{'id':2,'full_name':'New York Knicks'},'home_team_score':120,'visitor_team_score':110}
        page={'data':[nba,{**nba,'status_state':'in_progress','id':124}],'meta':{'next_cursor':None}}
        self.assertEqual(len(parse_basketball_json(json.dumps([page]),'nba',2026,NOW,mapping)['results']),1)
        with self.assertRaises(ValueError):
            parse_basketball_json(json.dumps([{**page,'meta':{'next_cursor':123}}]),'nba',2026,NOW,mapping)
        with self.assertRaises(ValueError):
            parse_basketball_json(json.dumps([page]),'nba',2026,NOW,'{}')
        college_map=json.dumps({'1':{'sourceName':'Duke','jujuName':'Duke Blue Devils'},'2':{'sourceName':'North Carolina','jujuName':'North Carolina Tar Heels'}})
        college={'id':111,'season':2027,'status':'final','seasonType':'regular','startTimeTbd':False,'startDate':'2026-12-20T00:00:00Z','homeTeamId':1,'homeTeam':'Duke','awayTeamId':2,'awayTeam':'North Carolina','homePoints':80,'awayPoints':70}
        self.assertEqual(parse_basketball_json(json.dumps([[college]]),'ncaab',2026,NOW,college_map)['results'][0]['home'],'Duke Blue Devils')
        with self.assertRaises(ValueError):
            parse_basketball_json(json.dumps([[{**college,'awayTeam':'Wrong school'}]]),'ncaab',2026,NOW,college_map)
