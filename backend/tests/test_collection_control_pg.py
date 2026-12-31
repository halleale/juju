"""CI service PostgreSQL only; no external network or real provider credentials."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import TestCase, skipUnless
from unittest.mock import patch, MagicMock
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import os
import uuid

from backend.collection_control import (worker_cycle, controlled_odds, period_contains, diagnose_held_quota,
                                        ensure_odds_period, _next_month_period, _rollover_observation,
                                        _require_dispatch_window)
from backend.providers import Providers, request
from backend.store import Store, BudgetExceeded

NOW = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
PERIOD = '2026-12-13T00:00:00Z/2027-01-13T00:00:00Z'
ENV = {'JUJU_RUNTIME_ROLE':'worker','JUJU_LIVE_COLLECTION':'1','ODDS_API_KEY':'fixture-only'}
OLD_PERIOD = '2026-12-26T00:00:00Z/2027-01-01T00:00:00Z'
NEW_PERIOD = '2027-01-01T00:00:00Z/2027-02-01T00:00:00Z'
RESET = datetime(2027, 1, 1, tzinfo=timezone.utc)
NEXT = RESET + timedelta(minutes=25)


def response(used, debit, date=None, remaining=None, age=None):
    cm = MagicMock()
    cm.__enter__.return_value.read.return_value = b'[]'
    cm.__enter__.return_value.headers = {
        'x-requests-used':str(used),'x-requests-remaining':str(20000-used if remaining is None else remaining),
        'x-requests-last':str(debit)}
    if date is not None:
        cm.__enter__.return_value.headers['Date'] = format_datetime(date, usegmt=True)
    if age is not None:
        cm.__enter__.return_value.headers['Age'] = str(age)
    return cm


class PeriodTests(TestCase):
    def test_provider_cycle_not_calendar_month(self):
        self.assertTrue(period_contains(PERIOD,NOW))
        self.assertTrue(period_contains(PERIOD,datetime(2027,1,2,tzinfo=timezone.utc)))
        self.assertFalse(period_contains(PERIOD,datetime(2027,1,13,tzinfo=timezone.utc)))
        self.assertFalse(period_contains('2026-12',NOW))


class RolloverProofTests(TestCase):
    def test_only_adjacent_utc_month_and_partial_opening_month(self):
        self.assertEqual(_next_month_period(OLD_PERIOD, RESET), NEW_PERIOD)
        self.assertEqual(_next_month_period(OLD_PERIOD, NEXT), NEW_PERIOD)
        for value, now in ((OLD_PERIOD, RESET-timedelta(seconds=1)),
                           (OLD_PERIOD, datetime(2027,2,1,tzinfo=timezone.utc)),
                           (PERIOD, datetime(2027,1,13,tzinfo=timezone.utc)),
                           ('malformed', NEXT), ('2026-11-01T00:00:00Z/2027-01-01T00:00:00Z', NEXT)):
            self.assertIsNone(_next_month_period(value, now))

    def test_boundary_is_half_open_and_guarded(self):
        for t in (RESET-timedelta(seconds=30), RESET-timedelta(seconds=1), RESET):
            with self.assertRaises(BudgetExceeded):
                _require_dispatch_window(OLD_PERIOD,t)
        _require_dispatch_window(OLD_PERIOD,RESET-timedelta(seconds=31))
        _require_dispatch_window(NEW_PERIOD,RESET)

    def test_headers_must_be_fresh_and_strictly_lower(self):
        def observed(used, debit=0, date=NEXT, **kw):
            headers=response(used,debit,date=date,**kw).__enter__.return_value.headers
            return _rollover_observation(headers,100,20000,NEXT,NEXT,NEW_PERIOD)
        self.assertEqual(observed(0)[0], 'verified_reset')
        self.assertEqual(observed(23)[1]['observedUsed'],23)
        self.assertEqual(observed(23)[0], 'verified_reset')
        self.assertEqual(observed(100)[0], 'ambiguous_reset')
        self.assertEqual(observed(101)[0], 'ambiguous_reset')
        self.assertEqual(observed(10,1)[0], 'unexpected_debit')
        self.assertEqual(observed(10,remaining=29990)[0], 'plan_mismatch')
        self.assertEqual(observed(10,date=NEXT-timedelta(minutes=2))[0], 'stale_observation')
        self.assertEqual(observed(10,date=RESET-timedelta(seconds=1))[0], 'stale_observation')
        self.assertEqual(observed(10,date=NEXT+timedelta(seconds=2))[0], 'stale_observation')
        headers=response(0,0,date=NEXT).__enter__.return_value.headers
        self.assertEqual(_rollover_observation(headers,100,20000,NEXT+timedelta(microseconds=999999),
                                               NEXT+timedelta(seconds=1),NEW_PERIOD)[0], 'verified_reset')
        self.assertEqual(_rollover_observation(headers,100,20000,NEXT+timedelta(seconds=2),
                                               NEXT+timedelta(seconds=3),NEW_PERIOD)[0], 'stale_observation')
        self.assertEqual(observed(10,age=1)[0], 'stale_observation')
        self.assertEqual(observed(10,date=None)[0], 'unverified')
        headers=response(0,0,date=NEXT).__enter__.return_value.headers
        self.assertEqual(_rollover_observation(headers,0,20000,NEXT,NEXT,NEW_PERIOD)[0], 'ambiguous_reset')
        self.assertEqual(_rollover_observation({'x-requests-last':'1'},100,20000,NEXT,NEXT,NEW_PERIOD)[0], 'unexpected_debit')

    def test_no_rollover_io_outside_exclusive_worker(self):
        client=MagicMock(store=MagicMock(backend='postgres'), transport=request,clock=lambda:NEXT)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen') as net:
            with self.assertRaises(BudgetExceeded):
                ensure_odds_period(client)
            net.assert_not_called()

    def test_rollover_compare_and_set_rejects_changed_row(self):
        store=MagicMock(backend='postgres')
        db=store.connect.return_value.__enter__.return_value
        def sql(statement, params=None):
            result=MagicMock()
            if statement.startswith('SELECT state'):
                result.fetchone.return_value=('enabled',100,20000,OLD_PERIOD)
            elif statement.startswith('SELECT 1 FROM provider_claims'):
                result.fetchone.return_value=None
            elif statement.startswith('UPDATE provider_control'):
                result.rowcount=0
            return result
        db.execute.side_effect=sql
        client=MagicMock(store=store,transport=request,clock=lambda:NEXT)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.collection_control.worker_owns_cycle',return_value=True), \
                patch('backend.providers.urllib.request.urlopen',return_value=response(7,0,date=NEXT)):
            with self.assertRaisesRegex(BudgetExceeded,'changed during quota rollover'):
                ensure_odds_period(client)
        statements=[call.args[0] for call in db.execute.call_args_list]
        self.assertIn('SELECT pg_advisory_xact_lock(87236402)',statements)
        self.assertTrue(any('FOR UPDATE' in st for st in statements))
        self.assertFalse(any(st.startswith('INSERT INTO snapshots') for st in statements))


class QuotaDiagnosticTests(TestCase):
    def test_observed_zero_debit_and_malformed_headers(self):
        store = MagicMock(backend='postgres')
        db = store.connect.return_value.__enter__.return_value
        db.execute.return_value.fetchone.return_value = ('enabled',100,20000,PERIOD)
        db.execute.return_value.fetchall.return_value = [('held-zero','quota-status',0)]
        store.latest.return_value = None
        client = MagicMock(store=store,transport=request,clock=lambda:NOW)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.collection_control.worker_owns_cycle',return_value=True), \
                patch('backend.providers.urllib.request.urlopen',return_value=response(100,0)) as net:
            observed=diagnose_held_quota(client)
            self.assertEqual(observed['status'],'matches_ledger')
            self.assertTrue(observed['paidCollectionHeld'])
            self.assertEqual(net.call_count,1)
            self.assertEqual(urlsplit(net.call_args.args[0].full_url).path,'/v4/sports/')
            store.save.assert_called_once()
            net.return_value.__enter__.return_value.headers={}
            self.assertEqual(diagnose_held_quota(client)['status'],'unverified')
            net.return_value=response(101,1)
            charged=diagnose_held_quota(client)
            self.assertEqual(charged['status'],'unexpected_debit')
            store.latest.return_value={'ingestedAt':NOW.isoformat(),'data':charged}
            self.assertEqual(diagnose_held_quota(client),charged)
            self.assertEqual(net.call_count,3)
            db.execute.return_value.fetchall.return_value=[('held-paid','nba:spreads',1)]
            self.assertIsNone(diagnose_held_quota(client))
            self.assertEqual(net.call_count,3)


@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class CollectionPostgresTests(TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        url=os.environ['JUJU_TEST_DATABASE_URL']
        self.schema='juju_test_'+uuid.uuid4().hex
        with psycopg.connect(url,autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        def cleanup():
            with psycopg.connect(url,autocommit=True) as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.addCleanup(cleanup)
        parts=urlsplit(url)
        query=parse_qsl(parts.query)+[('options','-csearch_path='+self.schema)]
        self.url=urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),parts.fragment))
        self.db=Store(url=self.url)
        with self.db.connect() as db:
            db.execute("INSERT INTO provider_control(provider,state,expected_used,quota_limit,period) VALUES(%s,%s,%s,%s,%s)",
                       ('odds','enabled',100,20000,PERIOD))

    def test_trial_saves_linked_facts_and_skips_attempts_across_cycles(self):
        from backend.ai_budget import MODEL, PRICING_URL, TOOLS_PRICING_URL, RESERVATION
        from backend.web_research import refresh_slate_research, cached_research
        from backend.tests.test_runtime_policy import PILOT
        from backend.tests.test_ai_budget import receipt
        now = datetime.now(timezone.utc)
        old = (now - timedelta(days=3)).isoformat()
        checked = (now - timedelta(minutes=5)).isoformat()
        env = {**PILOT, 'JUJU_LIVE_AI_RESEARCH':'1','JUJU_STAGING_RESEARCH_PILOT':'1',
               'OPENAI_API_KEY':'fixture','JUJU_AI_OPENING_FLOOR_MICROS':'1000000',
               'JUJU_AI_AUTHORIZED_UNTIL':(now+timedelta(hours=2)).isoformat(),
               'JUJU_AI_TRIAL_APPROVAL':','.join([checked,'4000000','1500000','d'*64,'e'*64,'c'*64])}
        with self.db.connect() as db:
            db.execute('INSERT INTO ai_budget_control VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (1,'enabled',1000000,2000000,2000000,old,old,'a'*64,'b'*64,MODEL,PRICING_URL,TOOLS_PRICING_URL))
            db.execute('INSERT INTO ai_research_claims VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,NULL,NULL)',
                       ('nba:old','nba','old',old,old,MODEL,'c'*64,'a'*64,'b'*64,RESERVATION,RESERVATION,'pending'))
        payload = receipt()
        text = 'Schedule: Home played last night. [source]'
        payload['output'][1]['content'] = [{'text':text,'annotations':[
            dict(type='url_citation',start_index=text.index('['),end_index=len(text),url='https://example.org/schedule')]}]
        games = [dict(league=league, eventId=str(i), home='Home',away='Away',
                      kickoff=(now+timedelta(minutes=60)).isoformat()) for i,league in enumerate(('nba','nba','nfl'))]
        with patch.dict(os.environ,env,clear=True), patch('backend.ai_budget._post',return_value=payload) as net:
            with worker_cycle(self.db):
                results = refresh_slate_research(self.db,games,now)
            self.assertEqual([r['state'] for r in results],['live','live'])
            self.assertEqual(cached_research(self.db,'nba','0')['summary'],'Home played last night.')
            with worker_cycle(self.db):
                results = refresh_slate_research(self.db,games,now+timedelta(minutes=1))
            self.assertEqual([r['eventId'] for r in results],['1'])
            self.assertEqual(net.call_count,3)
            from backend.tests.test_ai_budget import unfinished_search
            net.side_effect = [unfinished_search(), payload, payload]
            with patch.dict(os.environ, {'JUJU_AI_SPEND_CONTROL':'openai'}), worker_cycle(self.db):
                results = refresh_slate_research(self.db,[dict(g,eventId='fresh'+g['eventId']) for g in games],now)
                self.assertEqual([r['state'] for r in results], ['unavailable','live','live'])
                self.assertEqual(results[0]['reason'], 'research_unverified_search')
            self.assertEqual(net.call_count,6)

    def test_exclusive_owner_and_persisted_claim(self):
        second=Store(url=self.url)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',side_effect=[response(100,0),response(101,1)]) as net:
            client=Providers(self.db,clock=lambda:NOW)
            with worker_cycle(self.db):
                with self.assertRaises(BudgetExceeded):
                    with worker_cycle(second):
                        self.fail('second worker acquired exclusive lock')
                controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
                with self.assertRaises(BudgetExceeded):
                    controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            self.assertEqual(net.call_count,2)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT expected_used FROM provider_control WHERE provider='odds'").fetchone()[0],101)
            self.assertEqual(db.execute("SELECT state,actual FROM provider_claims").fetchone(),('complete',1))

    def test_drift_before_paid_call_blocks_after_restart(self):
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',return_value=response(101,0)) as net:
            client=Providers(self.db,clock=lambda:NOW)
            with worker_cycle(self.db), self.assertRaises(BudgetExceeded):
                controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            self.assertEqual(net.call_count,1)
            restarted=Store(url=self.url)
            with worker_cycle(restarted), self.assertRaises(BudgetExceeded):
                controlled_odds(Providers(restarted,clock=lambda:NOW),
                                'https://api.the-odds-api.com/v4/sports/fixture/odds','nfl:spreads',1)
            self.assertEqual(net.call_count,1)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT state FROM provider_claims").fetchone()[0],'pending')


    def test_held_zero_quota_claim_has_bounded_read_only_diagnostic(self):
        with self.db.connect() as db:
            db.execute("INSERT INTO provider_claims(claim_id,provider,target,at,reserved,state) VALUES(%s,%s,%s,%s,%s,%s)",
                       ('held-zero', 'odds', 'quota-status', NOW.isoformat(), 0, 'pending'))
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',return_value=response(104,0)) as net:
            client=Providers(self.db,clock=lambda:NOW)
            self.assertIsNone(diagnose_held_quota(client))
            with worker_cycle(self.db):
                observed=diagnose_held_quota(client)
                self.assertEqual(observed['status'],'mismatch')
                self.assertEqual(observed['expectedUsed'],100)
                self.assertEqual(observed['observedUsed'],104)
                self.assertTrue(observed['paidCollectionHeld'])
                self.assertEqual(diagnose_held_quota(client),observed)
                with self.assertRaises(BudgetExceeded):
                    controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            self.assertEqual(net.call_count,1)
            self.assertEqual(urlsplit(net.call_args.args[0].full_url).path,'/v4/sports/')
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT expected_used FROM provider_control WHERE provider='odds'").fetchone()[0],100)
            self.assertEqual(db.execute("SELECT state,actual FROM provider_claims").fetchone(),('pending',None))
        self.assertEqual(self.db.latest('provider-quota-diagnostic','held-zero')['data'],observed)

    def test_paid_pending_claim_never_probes(self):
        with self.db.connect() as db:
            db.execute("INSERT INTO provider_claims(claim_id,provider,target,at,reserved,state) VALUES(%s,%s,%s,%s,%s,%s)",
                       ('held-paid', 'odds', 'nba:spreads', NOW.isoformat(), 1, 'pending'))
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen') as net:
            with worker_cycle(self.db):
                self.assertIsNone(diagnose_held_quota(Providers(self.db,clock=lambda:NOW)))
            net.assert_not_called()

    def _rollover_setup(self):
        with self.db.connect() as db:
            db.execute("UPDATE provider_control SET period=%s,expected_used=2790 WHERE provider='odds'",(OLD_PERIOD,))
            db.execute("INSERT INTO provider_claims VALUES(%s,'odds','old',%s,1,'complete',1)",
                       ('old-paid',(RESET-timedelta(days=1)).isoformat()))
            db.execute("INSERT INTO usage(provider,at,credits) VALUES('odds',%s,1)",((RESET-timedelta(days=1)).isoformat(),))

    def test_worker_entry_rolls_once_and_preserves_history_nonzero_baseline(self):
        self._rollover_setup()
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',
                side_effect=[response(12,0,date=NEXT),response(12,0),response(13,1)]) as net:
            client=Providers(self.db,clock=lambda:NEXT)
            with worker_cycle(self.db):
                controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
                ensure_odds_period(client)
            self.assertEqual(net.call_count,3)
            first,second,third=[urlsplit(call.args[0].full_url).path for call in net.call_args_list]
            self.assertEqual((first,second,third),('/v4/sports/','/v4/sports/','/v4/sports/fixture/odds'))
            self.assertEqual(net.call_args_list[0].args[0].get_header('Cache-control'),'no-cache')
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT state, expected_used, quota_limit, period FROM provider_control").fetchone(),
                             ('enabled',13,20000,NEW_PERIOD))
            self.assertEqual(db.execute("SELECT target,state,actual FROM provider_claims ORDER BY at").fetchall(),
                             [('old','complete',1),('nba:spreads','complete',1)])
            self.assertEqual(db.execute("SELECT SUM(credits) FROM usage").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM snapshots WHERE provider='provider-quota-rollover'").fetchone()[0],1)
        receipt=self.db.latest('provider-quota-rollover',NEW_PERIOD)['data']
        self.assertEqual(receipt['status'],'rolled_over')
        self.assertEqual(receipt['previousExpectedUsed'],2790)
        self.assertEqual(receipt['previousPeriod'],OLD_PERIOD)
        self.assertEqual(receipt['observedUsed'],12)

    def test_pending_claim_prevents_rollover_entirely(self):
        self._rollover_setup()
        with self.db.connect() as db:
            db.execute("INSERT INTO provider_claims VALUES(%s,'odds','old-pending',%s,1,'pending',NULL)",
                       ('pending-paid',(RESET-timedelta(seconds=5)).isoformat()))
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen') as net:
            with worker_cycle(self.db), self.assertRaisesRegex(BudgetExceeded,'Unreconciled provider request'):
                ensure_odds_period(Providers(self.db,clock=lambda:NEXT))
            net.assert_not_called()
        self.assertIsNone(self.db.latest('provider-quota-rollover',NEW_PERIOD))

    def test_rollover_bad_proof_preserves_old_row_and_retries_only_free_status(self):
        self._rollover_setup()
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',side_effect=[
                response(2790,0,date=NEXT), response(5,0,date=NEXT-timedelta(minutes=3)),
                response(5,0,date=NEXT,remaining=99995), response(5,0,date=None),
                OSError('offline'), response(6,0,date=NEXT)]) as net:
            client=Providers(self.db,clock=lambda:NEXT)
            for status in ('ambiguous_reset','stale_observation','plan_mismatch','unverified','unverified'):
                with worker_cycle(self.db), self.assertRaises(BudgetExceeded):
                    controlled_odds(client,'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
                with self.db.connect() as db:
                    self.assertEqual(db.execute("SELECT expected_used,period FROM provider_control").fetchone(),(2790,OLD_PERIOD))
                self.assertEqual(self.db.latest('provider-quota-rollover',NEW_PERIOD)['data']['status'],status)
            with worker_cycle(self.db):
                ensure_odds_period(client)
            self.assertTrue(all(urlsplit(call.args[0].full_url).path=='/v4/sports/' for call in net.call_args_list))
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT expected_used,period FROM provider_control").fetchone(),(6,NEW_PERIOD))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM provider_claims").fetchone()[0],1)

    def test_unexpected_debit_holds_across_restart(self):
        self._rollover_setup()
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',
                return_value=response(2,1,date=NEXT)) as net:
            with worker_cycle(self.db), self.assertRaisesRegex(BudgetExceeded,'unexpected debit'):
                ensure_odds_period(Providers(self.db,clock=lambda:NEXT))
            restarted=Store(url=self.url)
            with worker_cycle(restarted), self.assertRaisesRegex(BudgetExceeded,'Unreconciled provider request'):
                ensure_odds_period(Providers(restarted,clock=lambda:NEXT))
            self.assertEqual(net.call_count,1)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT expected_used,period FROM provider_control").fetchone(),(2790,OLD_PERIOD))
            self.assertEqual(db.execute("SELECT target,state,reserved FROM provider_claims WHERE state='pending'").fetchone(),
                             ('quota-rollover-status','pending',0))

    def test_near_boundary_no_dispatch_or_claim(self):
        self._rollover_setup()
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen') as net:
            with worker_cycle(self.db), self.assertRaisesRegex(BudgetExceeded,'billing period boundary'):
                controlled_odds(Providers(self.db,clock=lambda:RESET-timedelta(seconds=15)),
                                'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            net.assert_not_called()
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM provider_claims WHERE state='pending'").fetchone()[0],0)

    def test_crossing_status_blocks_paid_and_leaves_pending(self):
        self._rollover_setup()
        current=[RESET-timedelta(seconds=31)]
        def delayed_status(*args,**kwargs):
            current[0]=RESET
            return response(2790,0)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',
                side_effect=delayed_status) as net:
            with worker_cycle(self.db), self.assertRaisesRegex(BudgetExceeded,'billing period boundary'):
                controlled_odds(Providers(self.db,clock=lambda:current[0]),
                                'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            self.assertEqual(net.call_count,1)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT target,state FROM provider_claims WHERE state='pending'").fetchone(),('nba:spreads','pending'))
            self.assertEqual(db.execute("SELECT expected_used,period FROM provider_control").fetchone(),(2790,OLD_PERIOD))

    def test_paid_receipt_crossing_even_if_matching_stays_pending(self):
        self._rollover_setup()
        now=[RESET-timedelta(seconds=40)]
        def delayed(*args,**kwargs):
            if urlsplit(args[0].full_url).path=='/v4/sports/':
                return response(2790,0)
            now[0]=RESET
            return response(2791,1)
        with patch.dict(os.environ,ENV,clear=True), patch('backend.providers.urllib.request.urlopen',side_effect=delayed) as net:
            with worker_cycle(self.db), self.assertRaisesRegex(BudgetExceeded,'crossed'):
                controlled_odds(Providers(self.db,clock=lambda:now[0]),'https://api.the-odds-api.com/v4/sports/fixture/odds','nba:spreads',1)
            self.assertEqual(net.call_count,2)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT expected_used,period FROM provider_control").fetchone(),(2790,OLD_PERIOD))
            self.assertEqual(db.execute("SELECT target,state FROM provider_claims WHERE state='pending'").fetchone(),('nba:spreads','pending'))


    def test_ai_budget_durable_claim_on_postgres(self):
        from backend.ai_budget import execute, ResearchHeld, MODEL, PRICING_URL, TOOLS_PRICING_URL
        from backend.tests.test_ai_budget import receipt
        now=datetime.now(timezone.utc)
        deadline=now+timedelta(hours=12)
        game={'league':'nba','eventId':'ci-fixture','kickoff':(now+timedelta(minutes=60)).isoformat()}
        with self.db.connect() as db:
            db.execute('INSERT INTO ai_budget_control VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (1,'enabled',1_000_000,3_000_000,4_000_000,now.isoformat(),deadline.isoformat(),
                        'a'*64,'b'*64,MODEL,PRICING_URL,TOOLS_PRICING_URL))
        env={**ENV,'JUJU_LIVE_AI_RESEARCH':'1','JUJU_AI_OPENING_FLOOR_MICROS':'1000000',
             'JUJU_AI_AUTHORIZED_UNTIL':deadline.isoformat()}
        with patch.dict(os.environ,env,clear=True), patch('backend.ai_budget._post',return_value=receipt()) as net:
            with worker_cycle(self.db):
                self.assertEqual(execute(self.db,game,'fixture prompt',now,'fake-only')[1],'complete')
            restarted=Store(url=self.url)
            with worker_cycle(restarted), self.assertRaises(ResearchHeld):
                execute(restarted,game,'fixture prompt',now,'fake-only')
            self.assertEqual(net.call_count,1)
        with self.db.connect() as db:
            row=db.execute('SELECT state,receipt_sha FROM ai_research_claims').fetchone()
            self.assertEqual(row[0],'complete')
            self.assertEqual(len(row[1]),64)
