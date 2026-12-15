from datetime import datetime, timezone
from unittest import TestCase
from backend.nfl_matchup_stats import MatchupStats,eligible_history,adjusted_totals

AT=datetime(2026,12,13,14,tzinfo=timezone.utc)
GAME=dict(home='Miami Dolphins',away='Chicago Bears',kickoff='2026-12-13T18:00:00Z')


def schedule_row(week,day):
    return dict(season='2026',game_type='REG',week=str(week),gameday=day,gametime='13:00',
                home_team='MIA',away_team='CHI',home_score='20',away_score='17',game_id=str(week))


def stats_row(week,team,other,epa=6):
    return dict(game_id=str(week),team=team,opponent_team=other,season='2026',week=str(week),
                season_type='REG',passing_epa=str(epa),attempts='30',sacks_suffered='2')


class MatchupStatsTests(TestCase):
    def test_excludes_current_week_and_duplicate_or_unpaired_games(self):
        schedule=[schedule_row(13,'2026-12-06'),schedule_row(14,'2026-12-13')]
        old=[stats_row(13,'MIA','CHI'),stats_row(13,'CHI','MIA')]
        same=[stats_row(14,'MIA','CHI',999),stats_row(14,'CHI','MIA',999)]
        self.assertEqual(eligible_history(schedule,old+same,'2026','14',AT),
                         [('MIA','CHI',6,32,2),('CHI','MIA',6,32,2)])
        for rows in ([old[0]],old+[old[0]],[old[0],stats_row(13,'CHI','NYG')]):
            self.assertEqual(eligible_history(schedule,rows,'2026','14',AT),[])

    def test_requires_verified_date_enough_games_and_pretip_snapshot(self):
        schedule=[schedule_row(i,f'2026-11-{i+1:02d}') for i in range(1,7)]
        schedule.append(schedule_row(14,'2026-12-13'))
        stats=[stats_row(i,t,o) for i in range(1,7) for t,o in [('CHI','MIA'),('MIA','CHI')]]
        member=MatchupStats(schedule,stats,AT)
        x=member.for_game(GAME,AT)
        self.assertFalse(x['usedInForecast'])
        self.assertEqual(x['teams']['Miami Dolphins']['games'],6)
        for q in ({**GAME,'kickoff':'2026-12-13T18:05:00Z'},{**GAME,'home':'New York Jets'}):
            self.assertIsNone(member.for_game(q,AT))
        self.assertIsNone(member.for_game(GAME,datetime(2026,12,13,13,tzinfo=timezone.utc)))

    def test_network_source_needs_verified_prior_publication(self):
        from backend.nfl_matchup_stats import fetch_matchup_stats,SCHEDULE_CSV
        from backend.providers import ProviderError
        day=AT.date()
        schedule=b'season,gameday\n2026,2026-12-13\n'
        stats=b'season,passing_epa\n2026,5\n'
        def source(at):
            return lambda url: (schedule,{}) if url==SCHEDULE_CSV else (stats,{'Last-Modified':at})
        good=fetch_matchup_stats(source('Sun, 13 Dec 2026 10:02:08 GMT'),lambda:AT,day)
        self.assertLess(good.observed,AT)
        for bad in ('garbage','Sun, 13 Dec 2026 16:02:08 GMT','Tue, 01 Dec 2026 16:02:08 GMT'):
            with self.assertRaises(ProviderError):
                fetch_matchup_stats(source(bad),lambda:AT,day)
