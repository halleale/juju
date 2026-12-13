from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.nfl_group_validation import GROUP, run_group, score_group
from backend.nfl_matchup_stats import SCHEDULE
from backend.nfl_margin import MarginModel
from backend.providers import normalize_odds
from backend.store import Store


class GroupTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/'shadow.sqlite'
        self.store=Store(self.path)
        self.tip=datetime(2026,12,13,21,25,tzinfo=timezone.utc)
        self.at=self.tip-timedelta(minutes=70)
        self.schedule=[dict(game_id='2026_14_NYG_SEA',game_type='REG',home_team='SEA',away_team='NYG',
                            gameday='2026-12-13',gametime='16:25')]
        self.home,self.away='Seattle Seahawks','New York Giants'
        stat={'games':9,'passOff':.09,'passAllowed':.04,'sackTakenRate':.06,'sackMadeRate':.07}
        self.row=dict(eventId='event-one',decisionKey='record-one',home=self.home,away=self.away,kickoff=self.tip.isoformat(),
                      nflMatchupStats={'teams':{self.home:stat,self.away:stat},'source':'https://example.com/stats',
                                       'observedAt':(self.at-timedelta(hours=5)).isoformat(),'scheduleSource':SCHEDULE})
        self.store.save('nfl-shadow-research','2026-12-13',{'rows':[self.row]},self.at-timedelta(hours=3))
        self.model=MarginModel([{'anchor':3.,'margin':n%8-2,'x':(0.,0.)} for n in range(600)])
        self.calls=0
        self.now=self.at

    def clock(self):
        return self.now

    def odds(self,league,market):
        self.calls+=1
        self.assertEqual((league,market),('nfl','spreads'))
        source_time=(self.at-timedelta(minutes=2)).isoformat()
        raw=[dict(id='event-one',sport_key='americanfootball_nfl',home_team=self.home,away_team=self.away,
                  commence_time=self.tip.isoformat(),bookmakers=[
                      dict(key=book,last_update=source_time,markets=[dict(key='spreads',last_update=source_time,
                          outcomes=[dict(name=side,point=line,price=-110)
                                    for side,line in ((self.home,-3),(self.away,3))])])
                      for book in ('draftkings','fanduel','betmgm')])]
        quotes=normalize_odds(raw,league,self.at.isoformat())
        self.now+=timedelta(seconds=1)
        self.store.save('odds','nfl:spreads',{'quotes':quotes},self.now)
        return self.store.latest('odds','nfl:spreads')

    def test_end_to_end_freeze_deduplicate_and_grade_original_offer(self):
        result=run_group(self,self.tip,self.schedule,self.model,{})
        self.assertEqual(result['onTimeForecasts'],1)
        self.assertFalse(result['publishPicks'])
        artifact=self.store.latest(GROUP,self.tip.isoformat())['data']['forecasts'][0]
        self.assertEqual(artifact['scheduleGameId'],'2026_14_NYG_SEA')
        with self.assertRaisesRegex(ValueError,'already attempted'):
            run_group(self,self.tip,self.schedule,self.model,{})
        self.assertEqual(self.calls,1)
        self.store.save('odds-finals','nfl',{'results':[dict(eventId='event-one',home=self.home,away=self.away,
            kickoff=self.tip.isoformat(),homeScore=20,awayScore=17,providerUpdatedAt=(self.tip+timedelta(hours=4)).isoformat())]},
            self.tip+timedelta(hours=5))
        grade=score_group(self.path,self.tip)
        self.assertEqual(grade['graded'],1)
        self.assertEqual(grade['sameCutoff']['model']['games'],1)
        self.assertIsNone(grade['sameCutoff']['bookNoVigDecided'])

    def test_no_call_outside_window_or_if_schedule_disagrees(self):
        with self.assertRaisesRegex(ValueError,'No schedule-matched'):
            run_group(self,self.tip,[],self.model,{})
        self.now=self.tip-timedelta(minutes=63)
        with self.assertRaisesRegex(ValueError,'Outside preflight'):
            run_group(self,self.tip,self.schedule,self.model,{})
        self.assertEqual(self.calls,0)

    def test_missed_response_cannot_write_or_retry(self):
        odds=self.odds
        def delayed(*args):
            result=odds(*args)
            self.now=self.tip-timedelta(minutes=60)+timedelta(seconds=1)
            return result
        self.odds=delayed
        result=run_group(self,self.tip,self.schedule,self.model,{})
        self.assertEqual(result['onTimeForecasts'],0)
        self.assertEqual(result['missing'],1)
        with self.assertRaisesRegex(ValueError,'already attempted'):
            run_group(self,self.tip,self.schedule,self.model,{})
        self.assertEqual(self.calls,1)
