import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import patch

from backend.api import slate
from backend.briefing import TARGET, build_findings
from backend.injuries import parse_report
from backend.providers import Providers, timestamp
from backend.scan import MINUTES, collect, scan
from backend.store import Store

KICKOFF = '2026-12-04T01:15:00Z'
T = timestamp('2026-12-04T00:52:00Z')
AWAY = 'Kansas City Chiefs'
HOME = 'Los Angeles Rams'
REPORT = '''<h1>2026 NFL Injury Report</h1>
<h2 class="d3-o-section-title">THURSDAY, DECEMBER 3RD</h2>
<section class="nfl-o-injury-report__unit">
<a class="nfl-c-matchup-strip__team-fullname" href="/teams/kansas-city-chiefs/">Chiefs</a>
<a class="nfl-c-matchup-strip__team-fullname" href="/teams/los-angeles-rams/">Rams</a>
<div class="d3-o-section-sub-title"><span>Chiefs</span></div>
<table><tr><th>Game Status</th></tr>
<tr><td>Example QB</td><td>QB</td><td>Knee</td><td>Limited</td><td>Questionable</td></tr>
<tr><td>Practice Only</td><td>QB</td><td>Knee</td><td>Limited</td><td></td></tr>
</table></section>'''


def quote(at, line=3.5, odds=-110, **extra):
    return dict(eventId='demo', away=AWAY, home=HOME, selection=AWAY, kickoff=KICKOFF,
                bookKey='draftkings', providerUpdatedAt=at.isoformat(), timestampScope='market',
                market='Spread', line=line, odds=odds, **extra)


def snapshot(at, *rows):
    return {'ingestedAt': at.isoformat(), 'data': {'quotes': rows}}


class BriefingTests(unittest.TestCase):
    def test_movement_price_pass_and_old_snapshot(self):
        before = snapshot(T, quote(T))
        now = T + timedelta(minutes=1)
        for point, odds, state, kind in [
            (2.5, -108, 'change', 'spread'), (3.5, -130, 'change', 'price'),
            (3.5, -111, 'pass', None), (3.5, -110, 'pass', None),
        ]:
            r = build_findings(snapshot(now, quote(now, point, odds)), before, {})[0]
            self.assertEqual(r['state'], state)
            if kind:
                self.assertEqual(r['moves'][0]['kind'], kind)
                self.assertEqual(r['moves'][0]['fromLine'], 3.5)
                self.assertEqual(r['moves'][0]['keyNumber'], kind == 'spread')
        late = now + timedelta(minutes=15)
        self.assertEqual(build_findings(snapshot(late, quote(late)), before, {})[0]['state'], 'insufficient')

    def test_never_infer_moves_from_missing_duplicate_or_nonadvancing_quotes(self):
        now = T + timedelta(minutes=1)
        previous = snapshot(T, quote(T))
        for rows in (
            [quote(T, 2.5)],
            [quote(now, 2.5), quote(now, 1.5)],
            [{**quote(now, 2.5), 'bookKey': 'fanduel'}],
            [{**quote(now, 2.5), 'timestampScope': 'book'}],
        ):
            self.assertEqual(build_findings(snapshot(now, *rows), previous, {})[0]['state'], 'insufficient')

    def test_injury_match_is_exact_and_pregame(self):
        matched = parse_report(REPORT, quote(T), T)
        self.assertEqual([r['status'] for r in matched['entries']], ['Questionable'])
        self.assertIsNone(parse_report(REPORT.replace('DECEMBER 3RD', 'DECEMBER 10TH'), quote(T), T))
        self.assertIsNone(parse_report(REPORT.replace('los-angeles-rams', 'seattle-seahawks'), quote(T), T))
        self.assertIsNone(parse_report(REPORT, quote(T), timestamp(KICKOFF)))

    def test_collect_log_and_api_without_spending_on_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + '/test.sqlite'
            db = Store(path)
            now = T
            sends = 0

            def transport(_):
                nonlocal sends
                sends += 1
                raw = dict(id='demo', sport_key='americanfootball_nfl', commence_time=KICKOFF,
                           home_team=HOME, away_team=AWAY, bookmakers=[dict(key='draftkings',
                           markets=[dict(key='spreads', last_update=now.isoformat(),
                           outcomes=[dict(name=AWAY, price=-110, point=3.5 if sends == 1 else 2.5)])])])
                return json.dumps([raw]).encode(), {'x-requests-remaining': '100'}

            class Injuries:
                def check(self, q):
                    return parse_report(REPORT, q, now)

            with patch.dict(os.environ, {'ODDS_API_KEY':'fixture', 'RESEARCH_DB_PATH': path,
                                         'ODDS_DAILY_CREDIT_LIMIT':'30', 'ODDS_MONTHLY_CREDIT_LIMIT':'450'}):
                client = Providers(db, transport, lambda: now)
                first = scan(client, Injuries())
                self.assertEqual(db.briefing(first['snapshotId'])[0]['state'], 'insufficient')
                self.assertIsNone(scan(client, Injuries()))
                now += timedelta(minutes=1)
                second = scan(client, Injuries())
                with patch('backend.api.utcnow', return_value=now):
                    result = slate('nfl', 'spreads')
                self.assertEqual(result['findings'][0]['moves'][0]['toLine'], 2.5)
                self.assertEqual(result['findings'][0]['injuries']['entries'][0]['player'], 'Example QB')
                self.assertFalse(result['recommendationsEnabled'])
                self.assertEqual(sends, 2)
                now += timedelta(minutes=1)
                third = scan(client, Injuries())
                self.assertEqual(db.briefing(third['snapshotId'])[0]['state'], 'pass')
                self.assertEqual(db.latest('odds', TARGET)['snapshotId'], third['snapshotId'])
                self.assertEqual(db.briefing(second['snapshotId'])[0]['state'], 'change')
                with patch('backend.api.utcnow', return_value=now+timedelta(minutes=3)):
                    self.assertEqual(slate('nfl', 'spreads')['findings'][0]['state'], 'insufficient')
                self.assertEqual(db.usage('odds', now)['dailyReservedCredits'], 3)

    def test_bounded_runner_skips_missed_slots(self):
        with tempfile.TemporaryDirectory() as d:
            db = Store(d + '/test.sqlite')
            dt = timestamp(KICKOFF)
            now = dt - timedelta(minutes=20)
            client = Providers(db, clock=lambda: now)
            calls = []
            def step(seconds):
                nonlocal now
                now += timedelta(seconds=seconds)
            def record(*_):
                calls.append(now)
                return {}
            with patch('backend.scan.scan', side_effect=record):
                self.assertEqual(collect(client, 'demo', dt, sleep=step), 16)
            self.assertEqual(len(MINUTES), 27)
            self.assertEqual(calls[-1], dt - timedelta(minutes=1))
