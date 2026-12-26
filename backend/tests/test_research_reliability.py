from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.agent_cycle import run
from backend.fair_value import sharp_fair_value
from backend.nba_injuries import ET
from backend.performance import _calibration
from backend.providers import Providers
from backend.reasoning import validate
from backend.reeval import monitor, _injury_flips, _line_moves
from backend.store import Store
from backend.web_research import _parse_research
import json


class ResearchReliabilityTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'research.sqlite')
        self.now = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(minutes=70)
        self.home = 'Boston Celtics'
        self.away = 'New York Knicks'

    def quotes(self, at, line):
        q = dict(eventId='game', league='nba', home=self.home, away=self.away,
                 kickoff=self.tip.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(at - timedelta(seconds=10)).isoformat(),
                 capturedAt=at.isoformat(), ingestedAt=at.isoformat(), period='full_game', timestampScope='market')
        return [{**q, 'selection': self.home, 'line': line, 'odds': -110},
                {**q, 'selection': self.away, 'line': -line, 'odds': -110}]

    def freeze(self):
        self.db.save('odds', 'nba:spreads', {'quotes': self.quotes(self.now, -4)}, self.now)
        client = Providers(self.db, lambda *a: self.fail('unexpected network'), lambda: self.now)
        return run(client)['leagues']['nba']['decisions'][0]

    def report(self, at, status):
        game = self.tip.astimezone(ET)
        base = {'gameDate': game.date().isoformat(), 'wallTime': game.strftime('%I:%M'),
                'matchup': 'NYK@BOS', 'team': self.home, 'player': 'Sample, Player', 'reason': ''}
        self.db.save('nba-official', 'injuries', {'publishedAt': at.isoformat(),
                     'url': 'https://www.nba.com/players/injury-report',
                     'rows': [{**base, 'status': status},
                              {**base, 'matchup': 'LAL@BOS', 'player': 'Wrong, Game', 'status': 'Out'},
                              {**base, 'team': 'Los Angeles Lakers', 'player': 'Wrong, Team', 'status': 'Out'},
                              {**base, 'wallTime': '01:01', 'player': 'Wrong, Time', 'status': 'Out'}]}, at)

    def test_injury_alert_matches_ordered_game_date_and_time_and_deduplicates(self):
        row = self.freeze()
        later = self.now + timedelta(minutes=3)
        self.report(later, 'Questionable')
        events = _injury_flips(self.db, row, later, True)
        self.assertEqual(len(events), 1)
        self.assertEqual([f['player'] for f in events[0]['flips']], ['Sample, Player'])
        self.assertEqual(_injury_flips(self.db, row, later, True), [])
        self.report(later + timedelta(minutes=1), 'Available')
        events = _injury_flips(self.db, row, later + timedelta(minutes=1), True)
        self.assertEqual(events[0]['flips'][0]['from'], 'Questionable')
        self.assertEqual(events[0]['flips'][0]['to'], 'Available')
        self.assertEqual(len(self.db.recent('agent-decision', 'nba')), 1)

    def test_line_changes_dedupe_and_return_to_original_is_new_change(self):
        row = self.freeze()
        later = self.now + timedelta(minutes=5)
        self.db.save('odds', 'nba:spreads', {'quotes': self.quotes(later, -5)}, later)
        history = self.db.recent('odds', 'nba:spreads', 8)
        self.assertEqual(len(_line_moves(self.db, row, history, later, True)), 1)
        self.assertEqual(_line_moves(self.db, row, history, later, True), [])
        again = later + timedelta(minutes=2)
        self.db.save('odds', 'nba:spreads', {'quotes': self.quotes(again, -4)}, again)
        events = _line_moves(self.db, row, self.db.recent('odds', 'nba:spreads', 8), again, True)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['moves'][0]['fromLine'], -5)
        self.assertEqual(events[0]['moves'][0]['toLine'], -4)
        self.assertEqual(len(self.db.recent('agent-decision', 'nba')), 1)

    def test_scheduled_marker_survives_buried_feed(self):
        self.freeze()
        later = self.tip - timedelta(minutes=45)
        self.assertTrue(any(e['trigger'] == 'scheduled_recheck' for e in monitor(self.db, later)))
        for i in range(90):
            self.db.save('agent-feed', 'alerts', {'kind': 'unrelated', 'id': i}, later)
        self.assertFalse(any(e['trigger'] == 'scheduled_recheck' for e in monitor(self.db, later)))

    def test_grounded_writer_rejects_unsupported_or_mismatched_claims(self):
        url = 'https://example.com/report'
        other = 'https://example.com/other'
        text = 'Player A is questionable.'
        packet = {'savedAt': self.now.isoformat(), 'evidence': [{'detail': text, 'sourceUrl': url}], 'sources': [url, other]}
        valid = {'thesis': text, 'countercase': text, 'invalidators': [text],
                 'citations': [{'claim': text, 'sourceUrl': url}]}
        self.assertIsNotNone(validate(valid, packet))
        self.assertIsNone(validate({**valid, 'thesis': 'Player B is out.'}, packet))
        self.assertIsNone(validate({**valid, 'citations': [{'claim': text, 'sourceUrl': other}]}, packet))
        self.assertIsNone(validate(valid, {'sources': []}))

    def test_web_research_requires_tool_retrieved_sources(self):
        url = 'https://example.com/report'
        invented = 'https://example.com/invented'
        payload = json.dumps({'summary': 'AI synthesis.', 'sources': [invented, url],
                              'injuries': [{'detail': 'Checked.', 'sourceUrl': url},
                                           {'detail': 'Invented.', 'sourceUrl': invented}]})
        self.assertEqual(_parse_research(payload, [])['state'], 'unavailable')
        result = _parse_research(payload, [url])
        self.assertEqual(result['sources'], [url])
        self.assertEqual(len(result['injuries']), 1)
        self.assertEqual(result['verification'], 'ai_summary_not_independently_verified')

    def test_market_comparison_uses_same_number_not_mismatched_quotes(self):
        q = self.quotes(self.now, -3.5)
        sharp = [{**o, 'bookKey': 'pinnacle'} for o in q]
        mismatched = self.quotes(self.now, -2.5)
        value = sharp_fair_value(sharp + mismatched, home=self.home, away=self.away, now=self.now, event_id='game')
        self.assertEqual(value['state'], 'reference_unavailable')
        self.assertEqual(value['comparisons'], [])
        self.assertIsNone(value['bestUsOffer'])
        self.assertIsNone(value['edgeVsSharp'])
        whole = self.quotes(self.now, -3)
        value = sharp_fair_value(whole + [{**o, 'bookKey': 'pinnacle'} for o in whole], home=self.home, away=self.away, now=self.now, event_id='game')
        self.assertEqual(value['state'], 'observed')
        self.assertEqual(value['probabilityMeaning'], 'market_implied_conditional_on_no_push')
        self.assertEqual(len(value['comparisons']), 2)
        self.assertIsNone(value['edgeVsSharp'])
        self.assertIsNone(value['bestUsOffer'])
        stale = sharp_fair_value(sharp + q, home=self.home, away=self.away, now=self.now + timedelta(minutes=6), event_id='game')
        self.assertEqual(stale['state'], 'sharp_unavailable')
        self.assertEqual(stale['comparisons'], [])

    def test_compose_market_uses_present_clock_and_rejects_wrong_game_identity(self):
        from backend.research_view import compose_decision
        row = self.freeze()
        later = self.now + timedelta(minutes=1)
        quotes = self.quotes(later, -4)
        complete = quotes + [{**q, 'bookKey': 'pinnacle'} for q in quotes]
        self.db.save('odds', 'nba:spreads', {'quotes': complete}, later)
        fresh = compose_decision(self.db, row, later)
        self.assertEqual(fresh['sharpFair']['state'], 'observed')
        self.assertEqual(fresh['pick']['tier'], 'NOT_EVALUATED')
        stale = compose_decision(self.db, row, later + timedelta(minutes=6))
        self.assertEqual(stale['sharpFair']['state'], 'sharp_unavailable')
        self.assertIsNone(stale['pick']['fairProbability'])
        newest = later + timedelta(minutes=7)
        quotes = self.quotes(newest, -4)
        wrong = {**quotes[0], 'kickoff': (self.tip + timedelta(minutes=10)).isoformat()}
        self.db.save('odds', 'nba:spreads', {'quotes': quotes + [{**q, 'bookKey': 'pinnacle'} for q in quotes] + [wrong]}, newest)
        self.assertEqual(compose_decision(self.db, row, newest)['sharpFair']['state'], 'sharp_unavailable')

    def test_calibration_grades_exact_side_and_quote_only_once(self):
        quote = self.quotes(self.now, -4.5)[1]
        grade = {'decisionKey': 'k', 'decision': {'home': self.home, 'kickoff': self.tip.isoformat()},
                 'offers': [{**self.quotes(self.now, -5.5)[0], 'settlement': 'cover'},
                            {**quote, 'settlement': 'loss'}]}
        shadow = {'decisionKey': 'k', 'frozenAt': self.now.isoformat(), 'evaluation': {
            'evaluatedOffer': {**quote, 'modelCoverGivenNoPush': .6, 'marketCoverGivenNoPush': .5}}}
        report = _calibration([shadow, shadow], [grade])
        self.assertEqual(report['samples'], 1)
        self.assertAlmostEqual(report['brier'], .36)
        self.assertAlmostEqual(report['marketBrier'], .25)
        wrong = {**shadow, 'evaluation': {'evaluatedOffer': {**shadow['evaluation']['evaluatedOffer'], 'line': 6.5}}}
        self.assertEqual(_calibration([wrong], [grade])['samples'], 0)
        self.assertEqual(_calibration([{**shadow, 'frozenAt': self.tip.isoformat()}], [grade])['samples'], 0)
