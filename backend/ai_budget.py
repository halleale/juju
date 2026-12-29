"""Fail-closed lifetime AI research budget for the standalone worker.

No opening state is seeded. The operator must reconcile all prior spend, ensure
other writers stopped, establish prepaid funds and renew dated pricing evidence.
Accounting is conservative, in integer micro-dollars, not an invoice quote.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from contextlib import contextmanager
from threading import local
from urllib.request import Request, build_opener, HTTPRedirectHandler
import os

from .collection_control import live_worker, worker_owns_cycle

MODEL = 'gpt-5.4-mini-2026-03-17'
LIFETIME_CAP = 4_500_000
MAX_TRIAL_TOTAL = 15_000_000
RESERVATION = 750_000
MAX_OUTPUT = 1000
MAX_INPUT_REPORTED = 410_000   # one full context window plus bounded initial prompt/tool overhead
MAX_SEARCH_CONTEXT = 128_000  # conservative duplicate search-content reserve
MAX_PROMPT_BYTES = 4096
MAX_RECEIPT_BYTES = 1_000_000
PRICING_URL = 'https://developers.openai.com/api/docs/models/gpt-5.4-mini'
TOOLS_PRICING_URL = 'https://developers.openai.com/api/docs/pricing'
PRICE_EVIDENCE_MAX_AGE = timedelta(hours=24)
# Published standard rates: $0.75 / million input, $4.50 / million output,
# $0.01 per web search; content billed at input price. Use no cache discount
# and conservatively add 10% regional pricing margin.
INPUT_RATE_NUM, INPUT_RATE_DEN = 3, 4
OUTPUT_RATE_NUM, OUTPUT_RATE_DEN = 9, 2
SEARCH_MICROS = 10_000
_scope = local()


class ResearchHeld(Exception):
    pass


def make_body(prompt):
    if not isinstance(prompt, str) or len(prompt.encode()) > MAX_PROMPT_BYTES:
        raise ResearchHeld('research_prompt_out_of_bounds')
    return json.dumps({
        'model': MODEL, 'input': prompt, 'tools': [{'type': 'web_search', 'search_context_size': 'low'}],
        'tool_choice': 'required', 'max_tool_calls': 1, 'max_output_tokens': MAX_OUTPUT,
        'reasoning': {'effort': 'low'}, 'service_tier': 'default', 'truncation': 'disabled',
        'store': False, 'background': False, 'stream': False,
    }, separators=(',', ':')).encode()


def _time(value):
    try:
        t = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if t.tzinfo:
            return t.astimezone(timezone.utc)
    except (ValueError, AttributeError, TypeError):
        pass
    raise ResearchHeld('invalid_budget_evidence_time')


def _valid_int(n):
    return type(n) is int and n >= 0


def _digest(s):
    return isinstance(s, str) and re.fullmatch('[a-f0-9]{64}', s) is not None


def _ceil(n, d):
    return (n+d-1)//d


def receipt_account(payload):
    """Return conservative charged micros and terminal status after exact bounds.
    Invalid/missing usage remains globally ambiguous, never automatically clears."""
    if not isinstance(payload, dict) or payload.get('model') != MODEL or payload.get('status') not in {'completed','incomplete'}:
        raise ResearchHeld('research_unverified_terminal')
    if payload.get('service_tier') not in {'default', 'auto'}:
        raise ResearchHeld('research_unverified_service_tier')
    if not isinstance(payload.get('id'), str) or not payload['id'].startswith('resp_'):
        raise ResearchHeld('research_unverified_response_id')
    usage = payload.get('usage')
    if not isinstance(usage, dict):
        raise ResearchHeld('research_missing_usage')
    inp, out, total = (usage.get(x) for x in ('input_tokens','output_tokens','total_tokens'))
    if not all(_valid_int(x) for x in (inp,out,total)) or total != inp + out or inp > MAX_INPUT_REPORTED or out > MAX_OUTPUT:
        raise ResearchHeld('research_usage_out_of_bounds')
    items = payload.get('output')
    if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
        raise ResearchHeld('research_missing_output_items')
    if any(i.get('type') not in {'web_search_call','message','reasoning'} for i in items):
        raise ResearchHeld('research_unexpected_tool')
    calls = [i for i in items if i.get('type') == 'web_search_call']
    if len(calls) != 1 or calls[0].get('status') != 'completed':
        raise ResearchHeld('research_unverified_tool_count')
    # Add a full extra search context allowance even if already in input usage.
    cost = _ceil((inp + MAX_SEARCH_CONTEXT)*INPUT_RATE_NUM, INPUT_RATE_DEN)
    cost += _ceil(out*OUTPUT_RATE_NUM, OUTPUT_RATE_DEN) + SEARCH_MICROS
    cost = _ceil(cost * 11, 10)
    if cost > RESERVATION:
        raise ResearchHeld('research_cost_exceeds_reservation')
    # Incomplete output is never usable. Maintain full reservation for terminal
    # truncation instead of claiming an exact refund.
    if payload['status'] == 'incomplete':
        if (payload.get('incomplete_details') or {}).get('reason') != 'max_output_tokens':
            raise ResearchHeld('research_unknown_incomplete_reason')
        return RESERVATION, 'charged_terminal'
    return cost, 'complete'


@contextmanager
def _lock(store):
    with store.connect() as db:
        if store.backend == 'postgres':
            db.execute('SELECT pg_advisory_xact_lock(87236405)')
        else:
            db.execute('BEGIN IMMEDIATE')
        yield db


def required_operator_floor_and_deadline():
    # Actual account balances, prior spend and key expiration stay in private
    # operator configuration. Never seed or publish them in source.
    try:
        floor = int(os.environ['JUJU_AI_OPENING_FLOOR_MICROS'])
        deadline = _time(os.environ['JUJU_AI_AUTHORIZED_UNTIL'])
        if floor < 0 or floor > LIFETIME_CAP:
            raise ValueError()
        return floor, deadline
    except (KeyError, ValueError):
        raise ResearchHeld('research_missing_operator_budget_bounds')


def _stage_trial(db, store, now, floor, deadline):
    """Under the reservation lock, apply one dated approval to an expired ledger.

    The private worker configuration attests to billing and published rates.
    Never clear a new ambiguous request, extend a deadline, or reset totals.
    """
    try:
        checked, prepaid, limit, spend, prices, previous = os.environ['JUJU_AI_TRIAL_APPROVAL'].split(',')
        prepaid, limit = int(prepaid), int(limit)
    except (KeyError, ValueError):
        raise ResearchHeld('research_trial_approval_missing') from None
    if not (_time(checked) <= now < deadline <= _time(checked) + PRICE_EVIDENCE_MAX_AGE
            and RESERVATION <= limit <= 2 * RESERVATION and prepaid >= limit
            and all(_digest(v) for v in (spend, prices, previous)) and spend != prices):
        raise ResearchHeld('research_trial_approval_invalid')
    row = db.execute("SELECT state, opening_micros, expires_at, spend_proof_sha, pricing_proof_sha, "
                     "cap_micros, prepaid_remaining_micros, checked_at FROM ai_budget_control WHERE id=1").fetchone()
    if not row or row[0] != 'enabled' or row[1] > floor:
        raise ResearchHeld('research_trial_ledger_held')
    # This first trial is scoped to one fully reserved, past, receipt-less
    # claim. Renewals with a different ledger require separate review.
    old = db.execute(store._sql("SELECT state,kickoff,reserved_micros,accounted_micros FROM ai_research_claims "
                                "WHERE request_sha=? AND receipt_body IS NULL AND receipt_sha IS NULL"),
                     (previous,)).fetchall()
    cap = floor + RESERVATION + limit
    if (len(old) != 1 or _time(old[0][1]) >= _time(checked) or tuple(old[0][2:]) != (RESERVATION, RESERVATION)
            or cap > min(LIFETIME_CAP, floor + prepaid)):
        raise ResearchHeld('research_trial_history_mismatch')
    if old[0][0] == 'charged_unverified':
        # An explicit worker-only total can expand the current dated trial.
        # Bind to the original approval, including its immutable deadline.
        total = cap
        raw = os.getenv('JUJU_AI_TRIAL_CAP_MICROS')
        if raw is not None:
            if not re.fullmatch(r'[1-9][0-9]{0,7}', raw) or not cap < int(raw) <= min(
                    MAX_TRIAL_TOTAL, floor + prepaid):
                raise ResearchHeld('research_trial_total_invalid')
            total = int(raw)
        if (tuple(row[1:5]) != (floor, deadline.isoformat(), spend, prices)
                or row[5] not in (cap, total) or tuple(row[6:]) != (prepaid, checked)):
            raise ResearchHeld('research_trial_approval_changed')
        if row[5] != total:
            # Same transaction as the claim. Any pending, duplicate, expired
            # or otherwise invalid reservation rolls the change back.
            db.execute(store._sql("UPDATE ai_budget_control SET cap_micros=? WHERE id=1 AND cap_micros=?"),
                       (total, cap))
        return total
    if os.getenv('JUJU_AI_TRIAL_CAP_MICROS') is not None:
        raise ResearchHeld('research_trial_not_initialized')
    if (old[0][0] != 'pending' or _time(row[2]) > _time(checked) or row[3] == spend
            or db.execute('SELECT COUNT(*) FROM ai_research_claims').fetchone()[0] != 1):
        raise ResearchHeld('research_trial_history_mismatch')
    db.execute(store._sql("UPDATE ai_research_claims SET state='charged_unverified' WHERE request_sha=? "
                          "AND state='pending'"), (previous,))
    db.execute(store._sql("UPDATE ai_budget_control SET opening_micros=?,prepaid_remaining_micros=?,cap_micros=?,"
                          "checked_at=?,expires_at=?,spend_proof_sha=?,pricing_proof_sha=?,model=?,pricing_url=?,"
                          "tools_pricing_url=? WHERE id=1"),
               (floor, prepaid, cap, checked, deadline.isoformat(), spend, prices, MODEL, PRICING_URL, TOOLS_PRICING_URL))


def _reserve(store, game, now, body):
    league, eid = game.get('league'), game.get('eventId')
    if league not in {'nfl','nba','ncaab'} or not isinstance(eid,str) or not re.fullmatch(r'[a-zA-Z0-9:_-]{1,128}',eid):
        raise ResearchHeld('research_invalid_game_identity')
    tip = _time(game.get('kickoff'))
    if not timedelta(minutes=10) <= tip-now <= timedelta(minutes=110):
        raise ResearchHeld('research_outside_pregame_window')
    key = f'{league}:{eid}'
    opening_floor, key_stop = required_operator_floor_and_deadline()
    with _lock(store) as db:
        ceiling = LIFETIME_CAP
        if os.getenv('JUJU_STAGING_RESEARCH_PILOT') == '1':
            ceiling = _stage_trial(db, store, now, opening_floor, key_stop) or LIFETIME_CAP
        row = db.execute("SELECT state, opening_micros, prepaid_remaining_micros, cap_micros, checked_at, expires_at, spend_proof_sha, pricing_proof_sha, model, pricing_url, tools_pricing_url FROM ai_budget_control WHERE id=1").fetchone()
        if not row or row[0] != 'enabled':
            raise ResearchHeld('paid_research_held_pending_budget_reconciliation')
        _, opening, remaining, cap, checked, expiry, spend_sha, price_sha, model, purl, turl = row
        checked, expiry = _time(checked), _time(expiry)
        if not (checked <= now < expiry <= min(checked+PRICE_EVIDENCE_MAX_AGE,key_stop)):
            raise ResearchHeld('research_budget_or_pricing_proof_expired')
        if not (_digest(spend_sha) and _digest(price_sha) and spend_sha != price_sha and model==MODEL and purl==PRICING_URL and turl==TOOLS_PRICING_URL):
            raise ResearchHeld('research_missing_verified_budget_or_pricing_reference')
        if not all(_valid_int(n) for n in (opening,remaining,cap)) or not opening_floor <= opening <= cap <= min(ceiling, opening+remaining):
            raise ResearchHeld('research_invalid_opening_budget')
        if db.execute("SELECT 1 FROM ai_research_claims WHERE state='pending' LIMIT 1").fetchone():
            raise ResearchHeld('research_pending_reconciliation')
        if db.execute(store._sql('SELECT 1 FROM ai_research_claims WHERE event_key=?'),(key,)).fetchone():
            raise ResearchHeld('research_game_already_attempted')
        accounted = db.execute('SELECT COALESCE(SUM(accounted_micros),0) FROM ai_research_claims').fetchone()[0]
        if opening + accounted + RESERVATION > cap:
            raise ResearchHeld('research_lifetime_budget_exhausted')
        db.execute(store._sql('INSERT INTO ai_research_claims(event_key,league,event_id,kickoff,claimed_at,model,request_sha,spend_proof_sha,pricing_proof_sha,reserved_micros,accounted_micros,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)'),
                   (key,league,eid,tip.isoformat(),now.isoformat(),MODEL,hashlib.sha256(body).hexdigest(),spend_sha,price_sha,RESERVATION,RESERVATION,'pending'))
    return key


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(body, key):
    if (not live_worker() or not worker_owns_cycle() or os.getenv('JUJU_LIVE_AI_RESEARCH') != '1'
            or getattr(_scope,'request_sha',None) != hashlib.sha256(body).hexdigest()):
        raise ResearchHeld('paid_research_held')
    request = Request('https://api.openai.com/v1/responses', data=body,
                      headers={'Authorization':f'Bearer {key}','Content-Type':'application/json'}, method='POST')
    with build_opener(_NoRedirect()).open(request, timeout=75) as response:
        data = response.read(MAX_RECEIPT_BYTES+1)
    if len(data)>MAX_RECEIPT_BYTES:
        raise ResearchHeld('research_receipt_too_large')
    return json.loads(data)


def execute(store, game, prompt, now, key, *, offline_transport=None):
    # No production bypass: injected transport only accepted on local SQLite;
    # test transport NEVER selected for real PostgreSQL. Direct raw HTTP disabled.
    if offline_transport is None:
        if store.backend != 'postgres' or not live_worker() or not worker_owns_cycle() or os.getenv('JUJU_LIVE_AI_RESEARCH')!='1':
            raise ResearchHeld('paid_research_held_pending_budget_reconciliation')
        transport = _post
        now = datetime.now(timezone.utc)  # production cannot backdate a claim
    else:
        if store.backend != 'sqlite':
            raise ResearchHeld('research_offline_transport_requires_sqlite')
        transport = offline_transport
    body = make_body(prompt)
    event_key = _reserve(store,game,now,body)
    # Any exception after reservation leaves pending full charge, blocks all
    # subsequent requests, and cannot be retried for this game.
    _scope.request_sha = hashlib.sha256(body).hexdigest()
    try:
        payload = transport(body,key)
    finally:
        _scope.request_sha = None
    # Preserve a bounded provider receipt even when its accounting or tool
    # verification fails. Keep the full reservation pending and never publish
    # its contents as game research. This gives the operator evidence for
    # reconciliation without relaxing the budget gate or retrying the game.
    raw = json.dumps(payload,sort_keys=True,separators=(',', ':'),allow_nan=False)
    if len(raw.encode()) > MAX_RECEIPT_BYTES:
        raise ResearchHeld('research_receipt_too_large')
    receipt_sha = hashlib.sha256(raw.encode()).hexdigest()
    try:
        cost,status = receipt_account(payload)
    except ResearchHeld:
        with _lock(store) as db:
            db.execute(store._sql('UPDATE ai_research_claims SET receipt_sha=?,receipt_body=? WHERE event_key=? AND state=?'),
                       (receipt_sha,raw,event_key,'pending'))
        raise
    with _lock(store) as db:
        db.execute(store._sql('UPDATE ai_research_claims SET state=?,accounted_micros=?,receipt_sha=?,receipt_body=?,completed_at=? WHERE event_key=? AND state=?'),
                   (status,cost,receipt_sha,raw,datetime.now(timezone.utc).isoformat(),event_key,'pending'))
    return payload,status
