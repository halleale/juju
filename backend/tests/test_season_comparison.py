from datetime import timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.providers import timestamp
from backend.season_comparison import index, compare


class SeasonComparisonTests(TestCase):
    def setUp(self):
        self.now = timestamp('2027-01-01T21:00:00Z')
        self.game = dict(league='ncaab', home='San José St Spartans', away="Hawai'i Rainbow Warriors",
                         kickoff='2027-01-02T22:00:00Z')
        self.stats = dict(lastStart='2026-12-31T02:00:00Z', games=14, pace=71.34, opponentAdjustedNet=5.62)
        self.teams = {'San José State Spartans': self.stats, self.game['away']: dict(self.stats, opponentAdjustedNet=-3)}
        rev = 'a'*40
        self.data = dict(rolling=True, teams=self.teams, through=self.stats['lastStart'],
                         observedAt=self.now.isoformat(), revision=rev,
                         sourceUrl=f'https://raw.githubusercontent.com/sportsdataverse/hoopR-mbb-data/{rev}/mbb/team_box/parquet/team_box_2027.parquet')
        self.db = Mock()
        self.db.latest.return_value = dict(data=self.data, ingestedAt=self.now.isoformat())

    def pair(self):
        return compare(self.game, index(self.db,'ncaab',self.now), self.now)

    def test_slate_reads_once_and_never_infers_a_pick(self):
        ratings = index(self.db,'ncaab',self.now)
        pair = compare(self.game, ratings, self.now)
        self.assertEqual(pair['home']['adjustedNet'], 5.6)
        self.assertEqual(pair['away']['pace'], 71.3)
        self.assertEqual(set(pair), {'home','away','observedAt','sourceUrl'})
        for change in [dict(away='Other'),dict(home=self.game['away']),dict(scheduleChanged=True),
                       dict(scheduleOnly=True),dict(sample=True),dict(league='nba'),dict(kickoff=self.now.isoformat())]:
            self.assertIsNone(compare(dict(self.game,**change),ratings,self.now))
        self.db.latest.assert_called_once_with('ncaab-ratings','ncaab')

    def test_stale_untrusted_and_ambiguous_sources(self):
        for change in [dict(through='2026-12-01T01:00:00Z'),dict(rolling=False),dict(sample=True),
                       dict(sourceUrl='https://example.org'),dict(observedAt=(self.now+timedelta(seconds=1)).isoformat())]:
            with patch.dict(self.data,change):
                self.assertIsNone(self.pair())
        for change in [dict(games=2),dict(pace=float('nan')),dict(opponentAdjustedNet=None),
                       dict(lastStart='2027-01-01T02:00:00Z')]:
            with patch.dict(self.stats,change):
                self.assertIsNone(self.pair())
        self.teams['San Jose St Spartans'] = self.stats
        self.assertIsNone(self.pair())

    def test_comparison_is_private_and_keeps_existing_coverage(self):
        from backend.api import api_slate, _research_reader_view
        owner = SimpleNamespace(state=SimpleNamespace(auth=dict(mode='loopback',subject='local-dev')))
        reader = SimpleNamespace(state=SimpleNamespace(auth=dict(mode='user',subject='someone')))
        slate = dict(leagues=dict(ncaab=dict(games=[dict(self.game)],coverage={'marketOnly':1})))
        with patch('backend.api.read_saved_view',side_effect=lambda f:f(self.db)), \
                patch('backend.api.slate_summary',return_value=slate), patch('backend.api.archive_form.index',return_value={}), \
                patch('backend.api.utcnow',return_value=self.now):
            result = api_slate(owner,summary=True)
            self.assertIn('seasonComparison',result['leagues']['ncaab']['games'][0])
            self.assertNotIn('seasonComparison',str(_research_reader_view(reader,result)))
            self.assertEqual(result['leagues']['ncaab']['coverage']['marketOnly'],1)
