from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.nfl_qb_scenarios import build_qb_scenario

UTC=timezone.utc
TIP=datetime(2026,12,13,21,25,tzinfo=UTC)
CUT=TIP-timedelta(hours=1)


def lineup(player, role, **overrides):
    return dict({'eventId':'future-01','team':'MIA','position':'QB','playerId':player,'role':role,
                 'kickoffAt':TIP.isoformat(),'verified':True,
                 'sourceUrl':'https://www.nfl.com/news/fixture',
                 'publishedAt':(CUT-timedelta(minutes=40)).isoformat(),
                 'observedAt':(CUT-timedelta(minutes=30)).isoformat()}, **overrides)


def stats(player, week, epa, **overrides):
    completed=CUT-timedelta(weeks=week)
    return dict({'game_id':f'old-{week:02}','player_id':player,'position':'QB','passing_epa':epa,
                 'attempts':28,'sacks_suffered':2,'completedAt':completed.isoformat(),
                 'publishedAt':(completed+timedelta(hours=1)).isoformat(),
                 'observedAt':(completed+timedelta(hours=2)).isoformat(),
                 'sourceUrl':'https://github.com/nflverse/nflverse-data/releases/tag/stats_player'}, **overrides)


class QbScenarioTests(TestCase):
    def setUp(self):
        self.receipts=[lineup('qb-a','confirmed_starter'),lineup('qb-b','official_named_backup')]
        self.rows=[stats(p,w,e) for p,e in [('qb-a',9),('qb-b',-1.5)] for w in (1,2,3)]

    def build(self, **overrides):
        inputs={'event_id':'future-01','team':'MIA','kickoff_at':TIP.isoformat(),'cutoff_at':CUT.isoformat(),
                'lineup_receipts':self.receipts,'qb_games':self.rows}
        return build_qb_scenario(**{**inputs, **overrides})

    def test_hypothetical_swap_uses_shrunk_epa_and_has_no_points_or_picks(self):
        out=self.build()
        self.assertEqual(out['status'],'scenario_only')
        self.assertEqual(out['scenarioKind'],'hypothetical_swap')
        self.assertEqual(out['baseline']['dropbacks'],90)
        self.assertAlmostEqual(out['baseline']['shrunkEpaPerDropback'],27/190)
        self.assertAlmostEqual(out['matchupDelta']['replacementMinusBaseline'],-31.5/190)
        self.assertLess(out['matchupDelta']['leaveOneGameOutSensitivity'][0],
                        out['matchupDelta']['leaveOneGameOutSensitivity'][1])
        self.assertFalse(out['matchupDelta']['calibrated'])
        self.assertFalse(out['recommendationsEnabled'])
        self.assertIsNone(out['coverProbability'])
        self.assertIsNone(out['pointsAdjustment'])

    def test_conflicting_qb_identity_or_roles_are_rejected(self):
        for extra in (lineup('qb-c','confirmed_starter'),lineup('qb-c','official_named_backup'),
                      lineup('qb-b','confirmed_replacement_starter')):
            self.assertEqual(self.build(lineup_receipts=[*self.receipts,extra])['status'],'lineup_ambiguous')
        same=[self.receipts[0],lineup('qb-a','official_named_backup')]
        self.assertEqual(self.build(lineup_receipts=same)['status'],'lineup_ambiguous')

    def test_out_without_confirmed_role_wrong_event_and_untrusted_source_do_not_qualify(self):
        bad=[
            lineup('qb-a','out'),
            lineup('qb-a','confirmed_starter',verified=False),
            lineup('qb-a','confirmed_starter',eventId='wrong-event'),
            lineup('qb-a','confirmed_starter',sourceUrl='https://www.nfl.com.example.com/story'),
            lineup('qb-a','confirmed_starter',observedAt=(CUT+timedelta(seconds=1)).isoformat()),
            lineup('qb-a','confirmed_starter',kickoffAt=(TIP+timedelta(seconds=1)).isoformat()),
        ]
        for r in bad:
            self.assertEqual(self.build(lineup_receipts=[r,self.receipts[1]])['status'],'lineup_unverified')
        self.assertEqual(self.build(cutoff_at=TIP.isoformat())['status'],'invalid_event_or_cutoff')

    def test_late_vintage_target_game_and_ambiguous_latest_stat_cannot_leak(self):
        controls=[
            stats('qb-a',4,99,observedAt=(CUT+timedelta(seconds=1)).isoformat()),
            stats('qb-a',4,99,game_id='future-01'),
            stats('qb-a',4,99,publishedAt=(CUT+timedelta(seconds=1)).isoformat()),
            stats('qb-a',4,99),
            stats('qb-a',4,111),
        ]
        expected=self.build()
        actual=self.build(qb_games=[*self.rows,*controls])
        self.assertEqual(actual,expected)

    def test_small_sample_and_amendment_versions_fail_closed(self):
        incomplete=[r for r in self.rows if r['player_id']!='qb-b']+[stats('qb-b',1,9)]
        out=self.build(qb_games=incomplete)
        self.assertEqual(out['status'],'insufficient_qb_history')
        self.assertEqual(out['replacement']['games'],1)
        self.assertNotIn('matchupDelta',out)

    def test_verified_change_requires_explicit_old_and_replacement_roles(self):
        out=self.build(lineup_receipts=[lineup('qb-a','verified_usual_starter'),
                                       lineup('qb-b','confirmed_replacement_starter')])
        self.assertEqual(out['scenarioKind'],'verified_change')
