"""No-network ledger tests. SQLite proves durable semantics; PG advisory locks
are exercised by store integration only when a separately authorized PG exists."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from backend.ai_budget import execute, ResearchHeld, MODEL, PRICING_URL, TOOLS_PRICING_URL, RESERVATION
from backend.store import Store

NOW = datetime(2026,12,25,20,tzinfo=timezone.utc)


def game(eid='a'):
    return {'league':'nba','eventId':eid,'kickoff':(NOW+timedelta(minutes=60)).isoformat()}


def receipt(status='completed'):
    d={'id':'resp_fixture','status':status,'model':MODEL,'service_tier':'default',
       'usage':{'input_tokens':1000,'output_tokens':500,'total_tokens':1500},
       'output':[{'type':'web_search_call','status':'completed'},{'type':'message'}]}
    if status=='incomplete':
        d['incomplete_details']={'reason':'max_output_tokens'}
    return d


class BudgetTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'research.sqlite')
        self.calls=[]
        env = patch.dict(os.environ, {'JUJU_AI_OPENING_FLOOR_MICROS':'1000000',
                                     'JUJU_AI_AUTHORIZED_UNTIL':(NOW+timedelta(days=3)).isoformat()})
        env.start()
        self.addCleanup(env.stop)

    def provision(self, checked=NOW, opening=1_000_000, remaining=3_500_000, cap=4_500_000):
        with self.db.connect() as db:
            db.execute('INSERT INTO ai_budget_control VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (1,'enabled',opening,remaining,cap,checked.isoformat(),
                 (checked+timedelta(hours=12)).isoformat(),'a'*64,'b'*64,MODEL,PRICING_URL,TOOLS_PRICING_URL))

    def fake(self,body,key):
        self.calls.append(json.loads(body))
        return receipt()

    def run_fake(self,eid='a',transport=None,now=NOW):
        return execute(self.db,game(eid),'small prompt',now,'fixture',
                       offline_transport=transport or self.fake)

    def claims(self):
        with self.db.connect() as db:
            return db.execute('SELECT event_key,state,reserved_micros,accounted_micros,receipt_sha FROM ai_research_claims ORDER BY event_key').fetchall()

    def test_missing_private_operator_bound_blocks_even_with_control_row(self):
        self.provision()
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ResearchHeld):
                self.run_fake()
        self.assertEqual(self.calls,[])

    def test_only_native_urls_with_valid_offsets(self):
        from backend.web_research import _verified_native_citations
        payload={'output':[{'type':'message','content':[{'text':'source text','annotations':[
            {'type':'url_citation','url':'https://example.com/good','start_index':0,'end_index':6},
            {'type':'url_citation','url':'https://example.com/bad','start_index':0,'end_index':500},
            {'url':'https://example.com/not-native','start_index':0,'end_index':6}]}]}]}
        self.assertEqual(_verified_native_citations(payload),['https://example.com/good'])

    def test_missing_proof_default_no_call(self):
        with self.assertRaises(ResearchHeld):
            self.run_fake()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.claims(),[])
        self.provision()
        with patch.dict(os.environ, {'JUJU_RUNTIME_ROLE':'worker','JUJU_LIVE_COLLECTION':'1','JUJU_LIVE_AI_RESEARCH':'1'},clear=True), patch('backend.ai_budget.build_opener') as net:
            with self.assertRaises(ResearchHeld):
                execute(self.db,game(),'prompt',NOW,'fixture')
            net.assert_not_called()

    def test_stale_proof_or_insufficient_balance(self):
        self.provision(checked=NOW-timedelta(days=2))
        with self.assertRaises(ResearchHeld):
            self.run_fake()
        with self.db.connect() as db:
            db.execute('DELETE FROM ai_budget_control')
        self.provision(remaining=100_000,cap=1_100_000)
        with self.assertRaises(ResearchHeld):
            self.run_fake()
        self.assertEqual(self.calls,[])

    def test_one_bounded_request_per_game_and_exact_terminal_receipt(self):
        self.provision()
        result,state=self.run_fake()
        self.assertEqual(state,'complete')
        actual=self.claims()[0]
        self.assertEqual(actual[1],'complete')
        self.assertEqual(actual[2],RESERVATION)
        self.assertGreater(actual[3],10_000)
        self.assertLess(actual[3],RESERVATION)
        self.assertEqual(len(actual[4]),64)
        d=self.calls[0]
        self.assertEqual((d['model'],d['max_tool_calls'],d['max_output_tokens']),(MODEL,1,1000))
        self.assertEqual(d['tools'],[{'type':'web_search','search_context_size':'low'}])
        self.assertEqual(d['service_tier'],'default')
        self.assertFalse(d['store'])
        # A line move or a retry cannot spend again for the same identity.
        with self.assertRaises(ResearchHeld):
            self.run_fake()
        self.assertEqual(len(self.calls),1)

    def test_ambiguous_transport_all_future_calls_blocked(self):
        self.provision()
        def timeout(*_):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.run_fake(transport=timeout)
        self.assertEqual(self.claims()[0][1:4],('pending',RESERVATION,RESERVATION))
        with self.assertRaises(ResearchHeld):
            self.run_fake(eid='other')
        self.assertEqual(self.calls,[])

    def test_terminal_truncation_full_reservation_and_no_retry(self):
        self.provision()
        _,status=self.run_fake(transport=lambda *_:receipt('incomplete'))
        self.assertEqual(status,'charged_terminal')
        self.assertEqual(self.claims()[0][1:4],('charged_terminal',RESERVATION,RESERVATION))
        with self.assertRaises(ResearchHeld):
            self.run_fake()
        self.assertEqual(self.calls,[])

    def test_mismatched_usage_keeps_full_pending(self):
        self.provision()
        bad=receipt()
        bad['usage']['total_tokens']=5
        with self.assertRaises(ResearchHeld):
            self.run_fake(transport=lambda *_:bad)
        self.assertEqual(self.claims()[0][1:4],('pending',RESERVATION,RESERVATION))
        with self.assertRaises(ResearchHeld):
            self.run_fake(eid='other')

    def test_rejected_tool_receipt_retained_without_releasing_budget(self):
        self.provision()
        bad = receipt()
        bad['output'] = [{'type': 'message'}]
        with self.assertRaisesRegex(ResearchHeld, 'research_unverified_tool_count'):
            self.run_fake(transport=lambda *_: bad)
        with self.db.connect() as db:
            row = db.execute('SELECT state,accounted_micros,receipt_sha,receipt_body,completed_at FROM ai_research_claims').fetchone()
        self.assertEqual(row[:2], ('pending', RESERVATION))
        self.assertEqual(len(row[2]), 64)
        self.assertEqual(json.loads(row[3]), bad)
        self.assertIsNone(row[4])
        with self.assertRaisesRegex(ResearchHeld, 'research_pending_reconciliation'):
            self.run_fake(eid='other')
        self.assertEqual(self.calls, [])

    def test_live_refresh_prioritizes_eligible_games_and_labels_holds(self):
        from backend.web_research import refresh_slate_research
        far = [{**game(f'far-{i}'), 'kickoff': (NOW+timedelta(hours=8)).isoformat(), 'materialMove': True} for i in range(6)]
        eligible = game('eligible')
        with patch('backend.web_research.research_configured', return_value=True), patch('backend.web_research.llm_api_key', return_value='fixture'), patch('backend.ai_budget.execute', side_effect=ResearchHeld('fixture_hold')) as execute_mock:
            results = refresh_slate_research(self.db, far+[eligible], NOW)
        self.assertEqual(execute_mock.call_count, 1)
        self.assertEqual([(r['league'],r['eventId'],r['reason']) for r in results], [('nba','eligible','fixture_hold')])

    def test_concurrent_workers_cannot_double_claim_shared_game(self):
        self.provision()
        def attempt(_):
            try:
                self.run_fake()
                return 'complete'
            except ResearchHeld:
                return 'blocked'
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(attempt,range(2)))
        self.assertEqual(sorted(outcomes),['blocked','complete'])
        self.assertEqual(len(self.calls),1)
