from datetime import timedelta
import json
import tempfile
import unittest

from backend.agent_cycle import decisions
from backend.nba_schedule import back_to_back, official_game, parse_schedule
from backend.providers import Providers, timestamp
from backend.store import Store


DAY='2026-12-10'
START='2026-12-11T00:00:00Z'
NOW=timestamp('2026-12-10T15:25:00Z')
GAME=dict(gameId='0022601216',home='CHA',away='NYK',tip=START,status=1)
QUOTE=dict(home='Charlotte Hornets',away='New York Knicks',kickoff='2026-12-11T00:10:00Z')
REPORT=dict(publishedAt='2026-12-10T15:15:00Z',url='https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-10_10_15AM.pdf',
    rows=[dict(matchup='NYK@CHA',gameDate=DAY,wallTime='07:00',team='New York Knicks',status='Doubtful',
               player='Anunoby, OG',reason='Injury')])


class ScheduleTests(unittest.TestCase):
    def test_extracts_only_nba_identity_from_official_cards(self):
        card=dict(gameId=GAME['gameId'],gameTimeUtc=START,gameStatus=1,leagueId='00',
                  homeTeam=dict(teamTricode='CHA',score='102'),awayTeam=dict(teamTricode='NYK'))
        payload=dict(props=dict(pageProps=dict(selectedDate=DAY,hasError=False,gameCardFeed=dict(modules=[
            dict(cards=[dict(cardData=card),dict(cardData={**card,'leagueId':'nbl','gameId':'0022601217'})])
        ]))))
        html=f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'.encode()
        self.assertEqual(parse_schedule(html,DAY),[{**GAME,'tip':timestamp(START).isoformat()}])
        with self.assertRaises(ValueError):
            parse_schedule(html,'2026-12-11')

    def test_only_unique_close_ordered_match_can_corroborate(self):
        self.assertEqual(official_game([GAME],QUOTE),GAME)
        self.assertIsNone(official_game([GAME,{**GAME,'gameId':'0022601234'}],QUOTE))
        self.assertIsNone(official_game([GAME],{**QUOTE,'kickoff':'2026-12-11T01:00:00Z'}))
        self.assertIsNone(official_game([GAME],{**QUOTE,'home':QUOTE['away'],'away':QUOTE['home']}))

    def test_corrobated_official_tip_joins_report_and_blocks_late_research(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(d+'/test.sqlite')
            def writeup(now,state):
                c=Providers(store,lambda *_: self.fail('Unexpected network'),lambda: now)
                quote=dict(QUOTE,eventId='one',selection=QUOTE['away'],bookKey='fanduel',market='Spread',
                           line=4.5,odds=-110,providerUpdatedAt=now.isoformat(),timestampScope='market')
                slate=dict(snapshotId=19,ingestedAt=now.isoformat(),data=dict(quotes=[quote]))
                schedule=[{**GAME,'status':state}] if state else []
                return decisions(c,'nba',slate,None,nba=REPORT,persist=False,nba_schedule=schedule)
            self.assertEqual(writeup(NOW,None)[0]['evidence'],[])
            row=writeup(NOW,1)[0]
            self.assertEqual(row['researchCutoff'],timestamp(START).isoformat())
            self.assertEqual(row['kickoff'],QUOTE['kickoff'])
            self.assertEqual(row['evidence'][0]['status'],'Doubtful')
            self.assertIn('Doubtful',' '.join(part['text'] for part in row['writeup']))
            self.assertEqual(writeup(NOW,2),[])
            self.assertEqual(writeup(timestamp(START)+timedelta(minutes=3),1),[])

    def test_back_to_back_requires_previous_days_final_and_never_infers_other_teams_rest(self):
        prior={**GAME,'gameId':'0022601000','home':'BKN','tip':'2026-12-10T00:00:00Z','status':3}
        signals=back_to_back([prior],GAME,QUOTE)
        self.assertEqual([e['team'] for e in signals],[QUOTE['away']])
        self.assertIn('back-to-back',signals[0]['detail'])
        self.assertEqual(back_to_back([{**prior,'status':1}],GAME,QUOTE),[])
