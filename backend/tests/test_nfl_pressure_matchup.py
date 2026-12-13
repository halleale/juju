"""Point-in-time pressure evidence: synthetic/scheme-controlled inputs only."""
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.nfl_pressure_matchup import PressureMatchup

ET = ZoneInfo('America/New_York')
FIRST = datetime(2026, 9, 13, 13, tzinfo=ET)
TARGET = FIRST + timedelta(days=35)
CHECKED = TARGET - timedelta(hours=2)
TARGET_ROW = {'kickoff': TARGET.isoformat(), 'away': 'Chicago Bears', 'home': 'Miami Dolphins'}


def game(gid, week, away, home, start, final=True):
    return {'game_id': gid, 'week': str(week), 'season': '2026', 'game_type': 'REG',
            'away_team': away, 'home_team': home, 'gameday': start.date().isoformat(), 'gametime': '13:00',
            'away_score': '17' if final else '', 'home_score': '20' if final else ''}


def fixtures():
    schedule, census, chart = [game('target', 6, 'CHI', 'MIA', TARGET, False)], [], []
    for week in range(1,6):
        start = FIRST + timedelta(days=7*(week-1))
        for code, opp in (('CHI','GB'),('MIA','BUF')):
            gid = f'{week}-{code}'
            schedule.append(game(gid,week,code,opp,start))
            for j,(off,defn) in enumerate(((code,opp),(opp,code))):
                for i in range(24):
                    play = {'game_id':gid, 'play_id': j*24+i+1, 'observed_at':(start+timedelta(days=1)).isoformat(),
                            'offense_team':off, 'defense_team':defn}
                    # Two different cuts: (0 blitzers, 5 total rushers)
                    # vs. (1 blitzer, 4 total rushers). Pressure observed for both.
                    n_blitzers = 0 if i < 16 else 1
                    n_pass_rushers = 5 if i < 8 else 4
                    pressured = (i < 8) or (i >= 20 and code == 'MIA')
                    census.append(play)
                    chart.append({**play, 'was_pressure':pressured, 'n_blitzers':n_blitzers,
                                  'n_pass_rushers':n_pass_rushers})
    return schedule,census,chart


def run(schedule,census,chart,checked=CHECKED):
    return PressureMatchup(schedule,census,chart,source_name='Reviewed sample',
                           source_url='https://example.com/schema').for_game(TARGET_ROW,checked)


class TestPressureMatchup(unittest.TestCase):
    def test_offense_defense_and_blitzer_rusher_splits_are_separate(self):
        schedule, census, chart = fixtures()
        result = run(schedule,census,chart)
        self.assertEqual(result['status'],'available')
        self.assertFalse(result['usedInForecast'])
        row = result['matchups'][0]
        self.assertEqual((row['offense'],row['defense']),('Chicago Bears','Miami Dolphins'))
        a,d = row['allowed'],row['generated']
        self.assertEqual(a['chartedDropbacks'],120)
        self.assertEqual(a['pressureRate'],.3333)
        self.assertEqual(d['pressureRate'],.5)
        self.assertEqual(a['noBlitzDropbacks'],80)
        self.assertEqual(a['noBlitzPressureRate'],.5)
        self.assertEqual(d['fourOrFewerPressureRate'],.25)
        self.assertEqual(a['fourOrFewerPressureRate'],0)
        self.assertIn('not a forecast',row['reason'])

    def test_cutoff_blocks_future_chart_revisions_and_target(self):
        s,c,h = fixtures()
        row = h[0]
        future_at = (CHECKED + timedelta(minutes=10)).isoformat()
        h += [{**row,'observed_at':future_at,'was_pressure':False}]
        early = run(s,c,h)
        later = run(s,c,h,CHECKED + timedelta(minutes=20))
        self.assertEqual(early['matchups'][0]['allowed']['pressureRate'],.3333)
        self.assertEqual(later['matchups'][0]['allowed']['pressureRate'],.325)
        self.assertEqual(datetime.fromisoformat(later['matchups'][0]['observedAt']),datetime.fromisoformat(future_at))
        self.assertEqual(run(s,c,h,TARGET)['status'],'unavailable')

    def test_absent_or_unproven_source_never_turns_sacks_into_pressure(self):
        s,c,h = fixtures()
        fake_sacks = [{**x,'was_pressure':None,'sack':True} for x in h]
        self.assertEqual(run(s,c,fake_sacks)['status'],'unavailable')
        self.assertEqual(run(s,c,fake_sacks)['matchups'][0]['allowed']['chartedDropbacks'],0)
        result = PressureMatchup(s,c,h).for_game(TARGET_ROW,CHECKED)
        self.assertIn('sacks are not a pressure substitute',result['reason'])
        self.assertIn('participation',result['sourceNotes'])

    def test_missing_blitz_never_inherits_rushers(self):
        s,c,h = fixtures()
        h = [{**x,'n_blitzers':None} for x in h]
        result=run(s,c,h)
        p = result['matchups'][0]['allowed']
        self.assertEqual(result['status'],'partial')
        self.assertIsNone(p['noBlitzPressureRate'])
        self.assertEqual(p['fourOrFewerPressureRate'],0)
        self.assertIn('counts total rushers, not blitz calls',result['matchups'][0]['reason'])

    def test_missing_games_and_missing_census_coverage_fail_closed(self):
        s,c,h = fixtures()
        h = [x for x in h if not x['game_id'].startswith(('1-','2-'))]
        result=run(s,c,h)
        p = result['matchups'][0]['allowed']
        self.assertIsNone(p['pressureRate'])
        self.assertEqual(p['eligibleGames'],5)
        self.assertEqual(p['chartCoverage'],.6)
        self.assertEqual(p['dropbacks'],120)

    def test_same_time_conflict_and_later_game_are_not_counted(self):
        s,c,h = fixtures()
        h += [{**h[0],'was_pressure':False}]
        s += [game('not-final', 4, 'CHI', 'GB', FIRST+timedelta(days=21), False)]
        s += [game('later', 5, 'CHI', 'GB', TARGET+timedelta(days=2))]
        r=run(s,c,h)['matchups'][0]['allowed']
        self.assertEqual(r['chartedDropbacks'],119)
        self.assertEqual(r['eligibleGames'],5)
        self.assertEqual(r['pressureRate'],.3277)


if __name__ == '__main__':
    unittest.main()
