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


def unfinished_search():
    obj = receipt()
    obj['max_tool_calls'] = 1
    obj['output'] = [{'type':'web_search_call', 'status':status, 'action':{'type':'search'}}
                     for status in ('completed','searching')] + [{'type':'message'}]
    return obj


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

    def trial(self):
        self.provision(checked=NOW-timedelta(days=2))
        with self.db.connect() as db:
            db.execute("INSERT INTO ai_research_claims VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ('nba:old','nba','old',(NOW-timedelta(days=1)).isoformat(),
                        (NOW-timedelta(days=1,minutes=30)).isoformat(),MODEL,'c'*64,'a'*64,
                        'b'*64,RESERVATION,RESERVATION,'pending',None,None,None))
        return {'JUJU_STAGING_RESEARCH_PILOT':'1',
                'JUJU_AI_AUTHORIZED_UNTIL':(NOW+timedelta(hours=24)).isoformat(),
                'JUJU_AI_TRIAL_APPROVAL':','.join([NOW.isoformat(),'5000000','1500000','d'*64,'e'*64,'c'*64])}

    def test_trial_accounts_for_full_old_reservation_and_never_resets_budget(self):
        with patch.dict(os.environ, self.trial()):
            with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                self.run_fake('old')
            self.assertEqual(self.claims()[0][1],'pending')  # transaction rolled back
            for eid in ('first','second'):
                self.run_fake(eid,transport=lambda *_:receipt('incomplete'))
            with self.assertRaisesRegex(ResearchHeld,'exhausted'):
                self.run_fake('third')
            self.assertEqual(self.claims()[1][1:], ('charged_unverified',RESERVATION,RESERVATION,None))
            with self.db.connect() as db:
                self.assertEqual(db.execute('SELECT cap_micros FROM ai_budget_control').fetchone()[0],3250000)

    def test_trial_rejects_stale_wrong_or_excess_approval_and_new_pending(self):
        cfg = self.trial()
        approval = cfg['JUJU_AI_TRIAL_APPROVAL']
        with patch.dict(os.environ, cfg):
            for bad in ('',approval.replace('c'*64,'f'*64),approval.replace('1500000','1500001'),
                        approval.replace('5000000','10'),approval.replace('e'*64,'d'*64)):
                with patch.dict(os.environ,{'JUJU_AI_TRIAL_APPROVAL':bad}), self.assertRaises(ResearchHeld):
                    self.run_fake()
            with patch.dict(os.environ,{'JUJU_AI_AUTHORIZED_UNTIL':NOW.isoformat()}), self.assertRaises(ResearchHeld):
                self.run_fake()
            self.assertEqual(self.calls,[])
            with self.assertRaises(TimeoutError):
                self.run_fake(transport=lambda *_: (_ for _ in ()).throw(TimeoutError()))
            with self.assertRaisesRegex(ResearchHeld,'pending_reconciliation'):
                self.run_fake('next')
            self.assertEqual(self.claims()[0][1],'pending')

    def test_native_report_only_uses_citations_on_same_fact(self):
        from backend.web_research import _linked_report
        text = 'Injury: Unverified claim\nMatchup: The hosts won at home. [source]\nSchedule: More unsupported text'
        note = dict(type='url_citation',url='https://example.com/game',
                    start_index=text.index('['),end_index=text.index(']')+1)
        payload = {'output':[{'type':'message','content':[{'text':text,'annotations':[note]}]}]}
        report = _linked_report(payload)
        self.assertEqual(report['summary'],'The hosts won at home.')
        self.assertEqual(report['matchup'][0]['sourceUrl'],note['url'])
        self.assertEqual(report['supportsSide'],'none')
        note['start_index'] = 0
        self.assertEqual(_linked_report(payload)['state'],'unavailable')
        note['start_index'] = len(text)+1
        self.assertEqual(_linked_report(payload)['state'],'unavailable')

    def test_trial_total_preserves_prior_usage_deadline_and_approval(self):
        with patch.dict(os.environ, self.trial()):
            self.run_fake('first')
            before = self.claims()
            for bad in ('', '0', '6000001', '3250000', '1e6'):
                with patch.dict(os.environ, {'JUJU_AI_TRIAL_CAP_MICROS': bad}), self.assertRaises(ResearchHeld):
                    self.run_fake('new')
            with patch.dict(os.environ, {'JUJU_AI_TRIAL_CAP_MICROS':'6000000'}):
                with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                    self.run_fake('first')
                with self.db.connect() as db:
                    self.assertEqual(db.execute('SELECT cap_micros FROM ai_budget_control').fetchone()[0],3250000)
                self.run_fake('next')
                self.run_fake('another')
                self.assertTrue(all(row in self.claims() for row in before))
                with self.db.connect() as db:
                    cap, expiry = db.execute('SELECT cap_micros,expires_at FROM ai_budget_control').fetchone()
                self.assertEqual((cap,expiry),(6000000,(NOW+timedelta(days=1)).isoformat()))
                with patch.dict(os.environ, {'JUJU_AI_AUTHORIZED_UNTIL':(NOW+timedelta(hours=23)).isoformat()}), self.assertRaises(ResearchHeld):
                    self.run_fake('changed')
            with self.assertRaisesRegex(ResearchHeld,'approval_changed'):
                self.run_fake('removed')

    def test_expanded_queue_balances_leagues_urgency_and_duplicate_games(self):
        from backend.web_research import refresh_slate_research
        games = [game(str(i)) for i in range(8)]
        games += [dict(game('urgent'),kickoff=(NOW+timedelta(minutes=20)).isoformat())]*2
        games.append(dict(game('other'),league='nfl'))
        with patch.dict(os.environ,{'JUJU_STAGING_RESEARCH_PILOT':'1','JUJU_AI_TRIAL_CAP_MICROS':'6000000'}), \
             patch('backend.web_research.research_game',side_effect=lambda db,g,now: dict(g,state='live')):
            results = refresh_slate_research(self.db,games,NOW)
        self.assertEqual([r['eventId'] for r in results],['urgent','other','0','1','2','3'])

    def test_recover_stored_search_once_and_keep_the_original_debit(self):
        from backend.ai_budget import reconcile_search_receipts
        self.provision()
        with self.assertRaisesRegex(ResearchHeld, 'unverified_search'):
            self.run_fake(transport=lambda *_: unfinished_search())
        self.assertEqual(self.claims()[0][1:4], ('charged_unverified',RESERVATION,RESERVATION))
        with self.db.connect() as db:
            db.execute("UPDATE ai_research_claims SET state='pending',completed_at=NULL")
        self.assertEqual(reconcile_search_receipts(self.db), 1)
        self.assertEqual(reconcile_search_receipts(self.db), 0)
        self.assertEqual(self.claims()[0][1:4], ('charged_unverified',RESERVATION,RESERVATION))
        with self.assertRaisesRegex(ResearchHeld, 'already_attempted'):
            self.run_fake()
        self.run_fake('b')
        self.assertEqual(len(self.calls), 1)

    def test_corrupt_search_stays_pending(self):
        from backend.ai_budget import reconcile_search_receipts
        self.provision()
        with self.assertRaises(ResearchHeld):
            self.run_fake(transport=lambda *_: unfinished_search())
        with self.db.connect() as db:
            db.execute("UPDATE ai_research_claims SET state='pending',completed_at=NULL,receipt_sha='wrong'")
        self.assertEqual(reconcile_search_receipts(self.db), 0)
        with self.assertRaisesRegex(ResearchHeld, 'pending_reconciliation'):
            self.run_fake('b')

    def test_provider_attempts_do_not_reserve_or_repeat(self):
        with patch.dict(os.environ, self.trial()):
            self.run_fake('a')
            with patch.dict(os.environ, {'JUJU_AI_SPEND_CONTROL':'openai'}):
                with self.assertRaises(TimeoutError):
                    self.run_fake('b',transport=lambda *_: (_ for _ in ()).throw(TimeoutError()))
                with self.assertRaisesRegex(ResearchHeld, 'already_attempted'):
                    self.run_fake('b')
                with self.assertRaisesRegex(ResearchHeld, 'unverified_search'):
                    self.run_fake('c',transport=lambda *_: unfinished_search())
                with self.assertRaisesRegex(ResearchHeld, 'unverified_response'):
                    self.run_fake('d',transport=lambda *_: {})
                for i in range(15):
                    self.run_fake('e'+str(i))
                rows=[row[1:4] for row in self.claims() if row[1].startswith('provider_')]
                self.assertEqual(rows, [('provider_started',0,0)] + [('provider_rejected',0,0)]*2
                                 + [('provider_complete',0,0)]*15)
            with self.assertRaisesRegex(ResearchHeld, 'provider_history'):
                self.run_fake('f')

    def test_unfinished_page_is_isolated_only_in_provider_mode(self):
        self.provision()
        from backend.ai_budget import receipt_account
        from backend.web_research import refresh_slate_research
        partial = unfinished_search()
        partial['output'][1]['action']['type'] = 'open_page'
        with self.assertRaisesRegex(ResearchHeld, 'unverified_tool_count'):
            receipt_account(partial)
        env = {'JUJU_STAGING_RESEARCH_PILOT':'1', 'JUJU_AI_SPEND_CONTROL':'openai'}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ResearchHeld, 'unverified_search'):
                self.run_fake('a', transport=lambda *_: partial)
            self.assertEqual(self.claims()[0][1:4], ('provider_rejected',0,0))
            with patch('backend.web_research.research_game', side_effect=[
                    dict(state='unavailable', reason='research_unverified_search'),
                    dict(state='live'), dict(state='unavailable', reason='research_unverified_response')]):
                results = refresh_slate_research(self.db, [game(k) for k in 'abcde'], NOW)
                self.assertEqual([r['state'] for r in results], ['unavailable','live','unavailable'])
            partial['output'][1]['status'] = 'completed'
            with self.assertRaisesRegex(ResearchHeld, 'unverified_tool_count'):
                receipt_account(partial, external=True)

    def test_one_moved_refresh_only_after_verified_completed_search(self):
        self.provision()
        env={'JUJU_STAGING_RESEARCH_PILOT':'1','JUJU_AI_SPEND_CONTROL':'openai'}
        with patch.dict(os.environ,env,clear=True):
            self.run_fake()
            later = NOW+timedelta(minutes=35)
            row = dict(game(),home='A',away='B',line=2.5,_refresh=True,marketObservedAt=later.isoformat())
            def attempt(**changes):
                return execute(self.db,dict(row,**changes),'refresh',later,'fixture',offline_transport=self.fake)
            with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                attempt()
            report = dict(game(),home='A',away='B',line=2,state='live',verification='linked',researchedAt=NOW.isoformat(),
                          marketObservedAt=NOW.isoformat(),sources=['https://example.org/game'],
                          researchConfidence='source_linked_ai_report_not_model_forecast',
                          situational=[dict(detail='Visitors played last night',sourceUrl='https://example.org/game')])
            self.db.save('web-research','nba:a',report,NOW)
            for invalid in [dict(line=2.25),dict(home='Other'),dict(marketObservedAt=NOW.isoformat())]:
                with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                    attempt(**invalid)
            from backend.web_research import refresh_slate_research
            with patch('backend.web_research.research_game',return_value=dict(state='live')) as search:
                refresh_slate_research(self.db,[dict(row,_refresh=False),game('b')],later)
                self.assertEqual([c.args[1]['eventId'] for c in search.call_args_list],['b','a'])
                self.assertTrue(search.call_args.args[1]['_refresh'])
            attempt()
            with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                attempt()
            self.assertEqual(len(self.calls),2)

    def test_external_after_local_expiration_preserves_stop_and_history(self):
        from backend.operational_status import budget_health
        self.provision(checked=NOW-timedelta(days=3))
        with self.assertRaisesRegex(ResearchHeld, 'expired'):
            self.run_fake()
        env={'JUJU_STAGING_RESEARCH_PILOT':'1', 'JUJU_AI_SPEND_CONTROL':'openai'}
        with patch.dict(os.environ, env, clear=True):
            self.run_fake()
            self.assertEqual(self.claims()[0][1:4], ('provider_complete',0,0))
            self.assertEqual(budget_health(self.db,NOW)['ai']['ledgerState'],'provider_managed')
            with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                self.run_fake()
            with self.db.connect() as db:
                db.execute("UPDATE ai_budget_control SET state='held'")
            with self.assertRaisesRegex(ResearchHeld,'provider_control_held'):
                self.run_fake('b')
        self.assertEqual(len(self.calls),1)

    def test_early_window_is_provider_only_and_preserves_near_tip_priority(self):
        from backend.web_research import refresh_slate_research
        self.provision()
        early = dict(game('early'),kickoff=(NOW+timedelta(minutes=165)).isoformat(),materialMove=True)
        far = dict(game('far'),kickoff=(NOW+timedelta(minutes=166)).isoformat())
        with self.assertRaisesRegex(ResearchHeld,'outside_pregame_window'):
            execute(self.db,early,'p',NOW,'k',offline_transport=self.fake)
        with patch.dict(os.environ,{'JUJU_STAGING_RESEARCH_PILOT':'1','JUJU_AI_SPEND_CONTROL':'openai'}):
            with patch('backend.web_research.research_game',side_effect=lambda db,g,t: dict(g,state='live')):
                results=refresh_slate_research(self.db,[early,far,game('near')],NOW)
                self.assertEqual([r['eventId'] for r in results],['near','early'])
            with self.assertRaisesRegex(ResearchHeld,'outside_pregame_window'):
                execute(self.db,far,'p',NOW,'k',offline_transport=self.fake)
            execute(self.db,early,'p',NOW,'k',offline_transport=self.fake)
            with self.assertRaisesRegex(ResearchHeld,'already_attempted'):
                execute(self.db,early,'p',NOW,'k',offline_transport=self.fake)
        self.assertEqual(len(self.calls),1)

    def test_provider_queue_handles_peak_skips_missing_evidence_and_stops_on_outage(self):
        from backend.web_research import refresh_slate_research
        games = [dict(game(str(i)),league='ncaab') for i in range(20)]
        games += [game('pro'),dict(game('next'),league='nfl'),
                  dict(game('urgent'),kickoff=(NOW+timedelta(minutes=20)).isoformat())]
        env={'JUJU_STAGING_RESEARCH_PILOT':'1','JUJU_AI_SPEND_CONTROL':'openai'}
        with patch.dict(os.environ, env, clear=True), patch('backend.web_research.research_game') as run:
            run.side_effect=lambda db,g,now: dict(g,state='unavailable',reason='research_missing_native_citations')
            rows=refresh_slate_research(self.db,games+games,NOW)
            self.assertEqual(len(rows),18)
            self.assertEqual(len({row['eventId'] for row in rows}),18)
            self.assertEqual(rows[0]['eventId'],'urgent')
            self.assertEqual({row['league'] for row in rows[:4]},{'ncaab','nfl','nba'})
            run.side_effect=[dict(state='unavailable',reason='research_http_429')]
            self.assertEqual(len(refresh_slate_research(self.db,games,NOW)),1)
            run.side_effect=None
            run.return_value=dict(state='live')
            with patch('backend.web_research.monotonic',side_effect=[10,11,490]):
                self.assertEqual(len(refresh_slate_research(self.db,games,NOW)),1)

    def test_rejected_evidence_is_removed_on_write_and_read(self):
        from backend.web_research import _linked_report, cached_research
        facts=['The hosts lead the series 51-27.', 'The team lists no players on its injury report.',
               'The game tips at 1:00 PM.', 'The visitors played twice this week.']
        parts=[]
        for i, fact in enumerate(facts):
            line='Matchup: '+fact+' [source]'
            note=dict(type='url_citation',url='https://example.org/'+str(i),
                      start_index=line.index('['),end_index=len(line))
            parts.append(dict(text=line,annotations=[note]))
        report=_linked_report(dict(output=[dict(type='message',content=parts)]))
        self.assertEqual(report['summary'],facts[-1])
        old_url='https://example.org/opponent-history/team'
        report['summary']=' '.join(facts)
        report['sources'].append(old_url)
        report['matchup'].append(dict(detail=facts[0],sourceUrl=old_url))
        self.db.save('web-research','nba:a',report,NOW)
        filtered=cached_research(self.db,'nba','a')
        self.assertEqual(filtered['summary'],facts[-1])
        self.assertEqual(filtered['sources'],['https://example.org/3'])
        self.assertIn(old_url,self.db.latest('web-research','nba:a')['data']['sources'])
