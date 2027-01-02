"""Real saved schedule responses, including records without market or source URLs."""
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.ask import answer
from backend.schedule_feed import source_url
from backend.store import Store


class AskScheduleTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(tmp.name + '/ask.db')
        self.now = datetime(2026, 12, 28, 18, tzinfo=timezone.utc)
        self.nfl = dict(eventId='football', home='New York Giants', away='Dallas Cowboys',
                        kickoff='2026-12-28T23:00:00Z')
        self.nba = dict(eventId='basketball', home='Brooklyn Nets', away='New York Knicks',
                        kickoff='2026-12-29T01:00:00Z')
        self.save('nfl', self.nfl)
        self.save('nba', self.nba)

    def save(self, league, *events):
        self.db.save('provider-events', league, dict(providerCoverageOnly=True,
                     source='The Odds API events', events=list(events)), self.now)

    def ask(self, text, **kwargs):
        return answer(self.db, text, now=self.now, **kwargs)

    def test_order_independent_team_match_and_follow_up(self):
        for leagues in [('nfl', 'nba'), ('nba', 'nfl')]:
            with self.subTest(leagues=leagues), patch('backend.research_view.LEAGUES', leagues):
                reply = self.ask('What is the latest on the New York Knicks?')
                self.assertEqual(reply['game']['eventId'], 'basketball')
                self.assertIn('Brooklyn Nets', reply['answer'])
                self.assertIn('08:00 PM ET', reply['answer'])
                self.assertNotIn('None', reply['answer'])
                self.assertEqual(reply['citations'], [])
                history = [{'reply': reply}]
                self.assertEqual(self.ask('What about their injuries?', history=history)['game'], reply['game'])
                self.assertEqual(self.ask('What about the Giants?', history=history)['game']['eventId'], 'football')
                self.assertIn('Which game', self.ask('What about New York?', history=history)['answer'])

    def test_repeated_team_requires_opponent_or_eastern_date(self):
        self.save('nba', self.nba, dict(self.nba, eventId='later', home='Boston Celtics',
                                        kickoff='2026-12-30T01:00:00Z'))
        question = 'Knicks?'
        prompt = self.ask(question)
        self.assertIn('Which game', prompt['answer'])
        clarified = self.ask('2026-12-29', history=[{'question': question, 'reply': prompt}])
        self.assertEqual(clarified['game']['eventId'], 'later')
        for question, expected in [('Knicks tonight', 'basketball'), ('Knicks tomorrow', 'later'),
                                   ('Knicks on 2026-12-28', 'basketball'), ('Knicks vs Celtics', 'later')]:
            self.assertEqual(self.ask(question)['game']['eventId'], expected)
        self.assertNotIn('game', self.ask('Knicks on 2026-12-31'))
        self.assertNotIn('game', self.ask('Show me magnets and giantsized prices'))

    def test_schedule_questions_skip_analysis_even_with_explicit_context(self):
        transport = Mock(side_effect=AssertionError('schedule must bypass model'))
        for q in ['Why pass?', 'What if the spread moves to -3?', 'Show the line history']:
            reply = self.ask(q, league='nba', event_id='basketball', transport=transport)
            self.assertIn('No verified offer', reply['answer'])
            self.assertFalse(reply['recommendationsEnabled'])
        self.assertIn('cannot give a pick', self.ask('Give me the pick', league='nba', event_id='basketball')['answer'])
        overview = self.ask('What games are scheduled?')['answer']
        self.assertEqual(overview.count('No verified offer'), 2)
        self.assertNotIn('None', overview)
        self.assertNotIn('n/a', overview)
        transport.assert_not_called()

    def test_unavailable_team_does_not_inherit_a_city_or_previous_matchup(self):
        first = self.ask('Giants?')
        history = [{'reply': first}]
        for question in ['What about the New York Knicks?', 'What about the Celtics?']:
            reply = self.ask(question, league='nfl', history=history)
            self.assertNotIn('game', reply)
            self.assertNotIn('Giants', reply['answer'])

    def test_public_fixture_cites_only_its_schedule(self):
        day = '2026-12-28'
        url = source_url('nba', day)
        game = dict(self.nba, eventId='public', away='Miami Heat', home='Toronto Raptors')
        self.db.save('public-scoreboard', 'nba:' + day, dict(games=[game], league='nba',
                     source='ESPN scoreboard', sourceUrl=url, day=day), self.now)
        reply = self.ask('What is the Miami Heat line?')
        self.assertEqual([c['sourceUrl'] for c in reply['citations']], [url])
        self.assertIn('No verified offer', reply['answer'])

    def test_explicit_pair_must_share_the_same_fixture(self):
        previous = self.ask('Giants?')
        history = [{'reply': previous}]
        for question in ['New York Knicks vs Dallas Cowboys', 'Why Knicks vs Celtics?',
                         'Giants @ Nets', 'New York Giants at Brooklyn Nets', 'Knicks against Giants', 'Knicks vs Knicks',
                         'Knicks vs Nets vs Cowboys', 'Knicks vs Nobody']:
            reply = self.ask(question, history=history)
            self.assertNotIn('game', reply, question)
            self.assertTrue(reply['needsMatchup'], question)
            self.assertIn('both teams', reply['answer'])
        for question in ['New York Knicks vs. Brooklyn Nets', 'Nets versus Knicks tonight',
                         'What about Knicks @ Nets?', 'Nets against Knicks', 'Knicks at Nets', 'Knicks at FanDuel', 'Knicks at 8 pm']:
            self.assertEqual(self.ask(question)['game']['eventId'], 'basketball')
        for question in ['Knicks vs Cowboys', 'Knicks vs Nets tomorrow', 'New York Giants vs Brooklyn Nets',
                         'New York Knicks vs Brooklyn Dodgers']:
            self.assertNotIn('game', self.ask(question, league='nba', event_id='basketball'))
        self.assertEqual(self.ask('Knicks against the spread?')['game']['eventId'], 'basketball')

    def test_shared_nickname_cannot_override_an_exact_opponent(self):
        college = dict(self.nba, eventId='college', away='Oklahoma St Cowboys', home='LSU Tigers')
        self.save('ncaab', college)
        self.assertNotIn('game', self.ask('Oklahoma St Cowboys vs New York Giants'))
        self.assertEqual(self.ask('Oklahoma St Cowboys vs Tigers')['game']['eventId'], 'college')
        self.assertNotIn('game', self.ask('Oklahoma St Cowboys vs Giants', league='nfl'))
