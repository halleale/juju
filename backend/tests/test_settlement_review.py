from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.agent_cycle import settle
from backend.check_operations import main
from backend.settlement_review import settlement_review
from backend.store import Store


class SettlementReviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'review.sqlite')
        self.tip = datetime(2026, 12, 26, 20, 40, tzinfo=timezone.utc)
        self.now = self.tip + timedelta(days=3)
        self.frozen = self.tip - timedelta(hours=2)
        self.identity = dict(eventId='a', home='Home', away='Away', kickoff=self.tip.isoformat())
        self.offers = [dict(self.identity, selection='Home', bookKey='one', line=-4, odds=-110,
                            capturedAt=self.frozen.isoformat()),
                       dict(self.identity, selection='Away', bookKey='two', line=3.5, odds=105,
                            capturedAt=self.frozen.isoformat())]
        self.row = dict(self.identity, league='nba', decisionKey='nba:a', offers=self.offers)
        self.db.save('agent-decision', 'nba', self.row, self.frozen)
        self.final = dict(self.identity, homeScore=94, awayScore=90,
                          providerUpdatedAt=(self.tip + timedelta(hours=3)).isoformat())

    def save(self, *finals, **fields):
        self.db.save('odds-finals', 'nba', dict(results=finals, **fields), self.tip + timedelta(hours=6))

    def review(self):
        with self.db.read_scope():
            result = settlement_review(self.db, self.now)
        self.assertEqual(result['decisions'], 1)
        self.assertEqual(result['offers'], 2)
        return result['rows'][0]

    def test_cli_reports_late_missing_scores_without_writing(self):
        output = StringIO()
        with patch('backend.check_operations.open_store', return_value=self.db), \
                patch('backend.check_operations.utcnow', return_value=self.now), redirect_stdout(output):
            self.assertEqual(main(['--settlements']), 2)
        row = json.loads(output.getvalue())['rows'][0]
        self.assertTrue(row['outsideCollectionWindow'])
        self.assertEqual(row['reason'], 'missing_final')
        self.assertIsNone(self.db.latest('agent-settlement'))

    def test_archived_exact_final_survives_later_empty_receipt_and_replay(self):
        self.save(self.final)
        self.save(self.final)
        self.save()
        row = self.review()
        self.assertEqual(row['reason'], 'ready_for_review')
        self.assertEqual(row['preview'], {'push': 1, 'loss': 1})
        self.assertEqual(self.review(), row)
        self.assertIsNone(self.db.latest('agent-settlement'))

    def test_start_disagreement_is_measured_without_rewriting_frozen_values(self):
        for seconds in (23, 96):
            self.save(dict(self.final, kickoff=(self.tip + timedelta(seconds=seconds)).isoformat()))
            result = self.review()
            if seconds == 23:
                self.assertEqual(result['reason'], 'start_mismatch')
                self.assertEqual(result['driftSeconds'], seconds)
            else:
                self.assertEqual(result['reason'], 'conflicting_starts')
            self.assertNotIn('preview', result)
        self.assertEqual(self.db.latest('agent-decision')['data'], self.row)

    def test_reject_conflicting_same_timestamp_and_duplicate_rows(self):
        self.save(self.final)
        self.save(dict(self.final, awayScore=89))
        self.assertEqual(self.review()['reason'], 'conflicting_scores')
        self.save(self.final, self.final)
        self.assertEqual(self.review()['reason'], 'duplicate_final')

    def test_reject_unfinished_and_unrelated_final(self):
        self.save(self.final, sample=True)
        self.assertEqual(self.review()['reason'], 'missing_final')
        self.save(dict(self.final, status='postponed'))
        self.assertEqual(self.review()['reason'], 'not_final')
        self.save(dict(self.final, home='Other'))
        self.assertEqual(self.review()['reason'], 'identity_conflict')

    def test_tampered_or_partial_offer_set_is_never_previewed(self):
        self.row['offers'][1]['capturedAt'] = self.tip.isoformat()
        self.db.save('agent-decision', 'nba', self.row, self.frozen)
        self.save(self.final)
        self.assertEqual(self.review()['reason'], 'duplicate_decision')

    def test_newer_correction_preserves_previous_grade(self):
        self.save(self.final)
        prior = {'decisionKey':'nba:a', 'eventId':'a', 'offers':settle(self.offers, self.final)}
        self.db.save('agent-settlement', 'nba', prior, self.tip + timedelta(hours=7))
        self.assertEqual(self.review()['reason'], 'settled')
        self.save(dict(self.final, homeScore=95, providerUpdatedAt=(self.tip+timedelta(hours=5)).isoformat()))
        self.assertEqual(self.review()['reason'], 'correction_review')
        self.assertEqual(self.db.latest('agent-settlement')['data'], prior)

    def test_incomplete_offer_set_is_held(self):
        from backend.settlement_review import plan_settlements
        self.save(self.final)
        self.row['offers'][1]['capturedAt'] = self.tip.isoformat()
        entry = plan_settlements(self.db,'nba',[self.row],self.now)['nba:a']
        self.assertEqual(entry['reason'], 'invalid_offer')
        self.assertNotIn('grades',entry)

    def test_worker_reuses_verified_receipt_and_never_pays_again_for_shifted_start(self):
        from backend.agent_cycle import run
        from backend.providers import Providers
        now = self.tip + timedelta(hours=8)
        self.save(dict(self.final, kickoff=(self.tip + timedelta(seconds=96)).isoformat()))
        self.save()
        client = Providers(self.db, clock=lambda:now)
        with patch('backend.agent_cycle.available_credits',return_value=200), \
                patch('backend.agent_cycle._refresh_league_odds',return_value=None), \
                patch('backend.agent_cycle.collect_finals') as collect:
            result = run(client, collect=True, include_context=False)
            collect.assert_not_called()
        self.assertEqual(result['leagues']['nba']['stillPending'],1)
        self.assertEqual(self.review()['queue'],'review')
        self.assertIsNone(self.db.latest('agent-settlement'))

    def test_empty_new_receipt_cannot_hide_exact_archived_final(self):
        from backend.agent_cycle import run
        from backend.providers import Providers
        self.save(self.final)
        expected = self.db.latest('odds-finals','nba')['snapshotId']
        self.save()
        client = Providers(self.db, clock=lambda:self.tip + timedelta(hours=8))
        run(client)
        run(client)
        self.assertEqual(len(self.db.recent('agent-settlement','nba')),1)
        self.assertEqual(self.db.latest('agent-settlement','nba')['data']['finalSnapshotId'],expected)
        self.assertEqual(self.review()['queue'],'closed')

    def scoreboard(self, **change):
        from backend.schedule_feed import ET, source_url
        day = self.tip.astimezone(ET).date().isoformat()
        game = dict(self.identity, eventId='espn:nba:123', sourceEventId='123', homeScore=94, awayScore=90)
        game.update(change)
        self.db.save('training-finals-nba', day, dict(ok=True,day=day,sourceUrl=source_url('nba',day),
                     games=[game]), self.tip+timedelta(hours=10))

    def test_corroborated_shift_replays_once_on_original_lines(self):
        from backend.settlement_review import recover_late
        self.save(dict(self.final,kickoff=(self.tip+timedelta(minutes=15)).isoformat()))
        self.scoreboard()
        self.assertEqual(self.review()['preview'], {'push':1,'loss':1})
        self.assertEqual(recover_late(self.db,self.now),1)
        self.assertEqual(recover_late(self.db,self.now),0)
        saved = self.db.latest('agent-settlement','nba')['data']
        self.assertEqual(saved['offers'][0]['kickoff'],self.identity['kickoff'])
        self.assertEqual(saved['offers'][0]['reconciliation']['scoreboardEventId'],'espn:nba:123')
        self.assertEqual(self.review()['queue'],'closed')
        self.scoreboard(awayScore=89)
        self.assertEqual(self.review()['reason'],'correction_review')
        self.assertEqual(self.db.latest('agent-settlement','nba')['data'],saved)

    def test_large_shift_is_held_even_with_matching_score(self):
        self.save(dict(self.final,kickoff=(self.tip+timedelta(minutes=15,seconds=1)).isoformat()))
        self.scoreboard()
        self.assertEqual(self.review()['reason'],'start_mismatch')

    def test_wrong_teams_and_conflicting_scores_never_unlock_grades(self):
        self.save(dict(self.final,kickoff=(self.tip-timedelta(minutes=5)).isoformat()))
        self.scoreboard(home='Away',away='Home')
        self.assertEqual(self.review()['reason'],'start_mismatch')
        self.scoreboard()
        self.assertEqual(self.review()['reason'],'start_mismatch')

    def test_two_frozen_decisions_for_same_shifted_event_are_held(self):
        from backend.settlement_review import recover_late
        self.save(dict(self.final,kickoff=(self.tip+timedelta(minutes=1)).isoformat()))
        self.scoreboard()
        self.db.save('agent-decision','nba',dict(self.row,decisionKey='other'),self.frozen)
        self.assertEqual(recover_late(self.db,self.now),0)
        self.assertIsNone(self.db.latest('agent-settlement'))

    def test_same_day_site_response_grades_without_completing_the_archive_day(self):
        from backend.schedule_feed import collect_sites, ET, source_url
        from backend.providers import Providers
        from backend.agent_cycle import run
        day = self.tip.astimezone(ET).date().isoformat()
        self.save(dict(self.final,kickoff=(self.tip+timedelta(minutes=3)).isoformat()))
        now = self.tip+timedelta(hours=6)
        def event(key, home, away, state):
            return dict(id=key,date=self.tip.isoformat(),competitions=[dict(date=self.tip.isoformat(),
                neutralSite=False,status=dict(type=dict(state=state,completed=state=='post',
                name='STATUS_FINAL' if state=='post' else 'STATUS_IN_PROGRESS')),
                competitors=[dict(team=dict(displayName=name),homeAway=side,score=score)
                             for name,side,score in [(home,'home','94'),(away,'away','90')]])])
        calls = []
        events = [event('123','Other','Visitors','post'),event('456','Home','Away','in')]
        def transport(url):
            calls.append(url)
            return json.dumps(dict(leagues=[dict(slug='nba')],events=events)), {}
        client = Providers(self.db,transport,lambda:now)
        collect_sites(client,'nba')
        self.assertEqual(self.review()['reason'],'start_mismatch')
        # Reuse another scheduled observation, without advancing the game date.
        events[1] = event('456','Home','Away','post')
        from backend.schedule_feed import _save_finals
        _save_finals(client,'nba',day,json.dumps(dict(leagues=[dict(slug='nba')],events=events)))
        run(client)
        self.assertEqual(self.review()['queue'],'closed')
        self.assertIsNone(self.db.latest('training-finals-nba',day))
        self.assertEqual(calls,[source_url('nba',day)])
        self.scoreboard(awayScore=89)
        self.assertEqual(self.review()['reason'],'correction_review')
