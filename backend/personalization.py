"""Private, account-scoped chat and opt-in watch notifications."""
import base64
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from datetime import timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

LEAGUES = {'nfl', 'nba', 'ncaab'}
MAX_TURNS = 16
MAX_WATCHES = 100
PERSONAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS personal_chat (
    owner TEXT NOT NULL, context_key TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (owner, context_key));
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY, owner TEXT NOT NULL, body TEXT NOT NULL, watched TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS push_receipts (
    endpoint TEXT NOT NULL, event_key TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (endpoint, event_key));
"""


def owner_key(auth, identity=None):
    mode = auth.get('mode')
    if mode == 'cursor':
        subject = (identity or {}).get('sub') if (identity or {}).get('verified') and (identity or {}).get('kind') == 'person' and not (identity or {}).get('simulated') else None
    elif mode in {'user', 'gateway', 'loopback'}:
        subject = auth.get('subject')
    else:
        return None
    if not subject:
        return None
    return hashlib.sha256(f'{mode}:{subject}'.encode()).hexdigest()


def context_key(league=None, event_id=None):
    if event_id and league not in LEAGUES:
        raise ValueError('A matchup needs its league.')
    if event_id and (len(event_id) > 160 or not re.fullmatch(r'[A-Za-z0-9_-]+', event_id)):
        raise ValueError('Invalid matchup identifier.')
    return f'{league or "all"}:{event_id or ""}'


def history(store, owner, context):
    if not owner:
        return []
    with store.connect() as db:
        row = db.execute(store._sql('SELECT body FROM personal_chat WHERE owner=? AND context_key=?'), (owner, context)).fetchone()
    return json.loads(row[0]) if row else []


def append_turn(store, owner, context, question, reply):
    if not owner:
        return []
    with store.connect() as db:
        if store.backend == 'postgres':
            db.execute('SELECT pg_advisory_xact_lock(87236406)')
        else:
            db.execute('BEGIN IMMEDIATE')
        row = db.execute(store._sql('SELECT body FROM personal_chat WHERE owner=? AND context_key=?'), (owner, context)).fetchone()
        turns = json.loads(row[0]) if row else []
        safe_reply = {k: reply[k] for k in ('answer', 'citations', 'recommendationsEnabled', 'demoFixtures', 'generatedAt') if k in reply}
        if reply.get('needsMatchup') is True:
            safe_reply['needsMatchup'] = True
        if reply.get('game'):
            safe_reply['game'] = {k: reply['game'][k] for k in ('league', 'eventId') if k in reply['game']}
        turns = (turns + [{'question': question, 'reply': safe_reply}])[-MAX_TURNS:]
        db.execute(store._sql('INSERT INTO personal_chat(owner,context_key,body) VALUES(?,?,?) ON CONFLICT(owner,context_key) DO UPDATE SET body=excluded.body'),
                   (owner, context, json.dumps(turns)))
    return turns


def clear_history(store, owner, context):
    if owner:
        with store.connect() as db:
            db.execute(store._sql('DELETE FROM personal_chat WHERE owner=? AND context_key=?'), (owner, context))


def _decode(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', value):
        raise ValueError('Invalid base64url key.')
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


def _encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def push_config():
    private = os.getenv('JUJU_PUSH_PRIVATE_KEY', '').strip()
    subject = os.getenv('JUJU_PUSH_SUBJECT', '').strip()
    if not private or not subject.startswith(('mailto:', 'https://')):
        return {'enabled': False, 'publicKey': None}
    try:
        key = serialization.load_der_private_key(_decode(private), None)
        if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError('Invalid curve')
        public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return {'enabled': True, 'publicKey': _encode(public)}
    except (ValueError, TypeError):
        return {'enabled': False, 'publicKey': None}


def valid_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 2048 or any(ord(c) < 33 for c in endpoint):
        return False
    try:
        uri = urlsplit(endpoint)
        host = uri.hostname or ''
        return (uri.scheme == 'https' and not uri.username and not uri.password and uri.port in (None, 443)
                and bool(uri.path.strip('/')) and not uri.fragment and
                (host in {'fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com'}
                 or host.endswith('.push.apple.com')))
    except ValueError:
        return False


def validate_subscription(subscription):
    if not isinstance(subscription, dict) or not valid_endpoint(subscription.get('endpoint')):
        raise ValueError('Unsupported browser push endpoint.')
    keys = subscription.get('keys') or {}
    if not isinstance(keys, dict):
        raise ValueError('Invalid browser keys.')
    try:
        public = _decode(keys.get('p256dh'))
        auth = _decode(keys.get('auth'))
        if len(public) != 65 or len(auth) != 16:
            raise ValueError('Wrong key length')
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
    except (ValueError, TypeError):
        raise ValueError('Invalid browser encryption keys.') from None
    return {'endpoint': subscription['endpoint'], 'keys': {'p256dh': keys['p256dh'], 'auth': keys['auth']}}


def valid_watches(watched):
    if not isinstance(watched, list) or len(watched) > MAX_WATCHES or not all(
        isinstance(item, str) and re.fullmatch(r'(nfl|nba|ncaab):[A-Za-z0-9_-]{1,160}', item) for item in watched
    ):
        raise ValueError('Invalid watchlist.')
    return sorted(set(watched))


DEFAULT_TOPICS = ('line_move', 'injury_flip')
ALERT_TEXT = {
    'line_move': 'Line or price changed',
    'injury_flip': 'Player availability changed',
    'research': 'New research available',
    'pick': 'New published pick or lean',
}


def _preferences(watched, topics):
    ids = valid_watches(watched)
    if topics is None:
        return json.dumps(ids)
    if not isinstance(topics, list) or any(topic not in ALERT_TEXT for topic in topics):
        raise ValueError('Invalid notification type.')
    return json.dumps({'ids': ids, 'topics': sorted(set(topics))})


def _read_preferences(raw):
    saved = json.loads(raw)
    # Existing subscriptions only opted in to line and availability changes.
    if isinstance(saved, list):
        return set(saved), set(DEFAULT_TOPICS)
    return set(saved['ids']), set(saved['topics'])


def save_subscription(store, owner, subscription, watched, topics=None):
    if not owner:
        raise ValueError('A personal session is required.')
    sub = validate_subscription(subscription)
    preferences = _preferences(watched, topics)
    with store.connect() as db:
        db.execute(store._sql('INSERT INTO push_subscriptions(endpoint,owner,body,watched) VALUES(?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET owner=excluded.owner,body=excluded.body,watched=excluded.watched'),
                   (sub['endpoint'], owner, json.dumps(sub), preferences))


def remove_subscription(store, owner, endpoint):
    with store.connect() as db:
        db.execute(store._sql('DELETE FROM push_subscriptions WHERE owner=? AND endpoint=?'), (owner, endpoint))


def update_watches(store, owner, endpoint, watched, topics=None):
    preferences = _preferences(watched, topics)
    with store.connect() as db:
        if topics is None:
            # Older clients sync only game IDs. Do not undo a device's explicit mute.
            previous = db.execute(store._sql('SELECT watched FROM push_subscriptions WHERE owner=? AND endpoint=?'),
                                  (owner, endpoint)).fetchone()
            if previous and isinstance(json.loads(previous[0]), dict):
                preferences = _preferences(watched, list(_read_preferences(previous[0])[1]))
        result = db.execute(store._sql('UPDATE push_subscriptions SET watched=? WHERE owner=? AND endpoint=?'),
                            (preferences, owner, endpoint))
        return result.rowcount > 0


def _claim(store, endpoint, event_key, now):
    with store.connect() as db:
        row = db.execute(store._sql('INSERT INTO push_receipts(endpoint,event_key,created_at) VALUES(?,?,?) ON CONFLICT(endpoint,event_key) DO NOTHING'),
                         (endpoint, event_key, now.isoformat()))
        return row.rowcount > 0


def _send(sub, payload):
    import requests
    from pywebpush import webpush, WebPushException
    class NoRedirectSession(requests.Session):
        def post(self, url, *args, **kwargs):
            if not valid_endpoint(url):
                raise ValueError('Unsupported push endpoint')
            kwargs['allow_redirects'] = False
            return super().post(url, *args, **kwargs)
    try:
        with NoRedirectSession() as session:
            response = webpush(subscription_info=sub, data=json.dumps(payload),
                               vapid_private_key=os.environ['JUJU_PUSH_PRIVATE_KEY'],
                               vapid_claims={'sub': os.environ['JUJU_PUSH_SUBJECT']},
                               ttl=900, timeout=3, requests_session=session)
        return response.status_code
    except WebPushException as exc:
        return exc.response.status_code if exc.response is not None else 0
    except (requests.RequestException, ValueError, OSError):
        return 0


def notify_matches(store, events, now, send=None, limit=20, *, include_slate=False):
    """Best-effort, bounded delivery; claim before send prevents duplicate alerts."""
    if not push_config()['enabled'] or not (events or include_slate):
        return {'sent': 0, 'failed': 0}
    send = send or _send
    with store.connect() as db:
        db.execute(store._sql('DELETE FROM push_receipts WHERE created_at<?'), ((now-timedelta(days=7)).isoformat(),))
        subscriptions = db.execute('SELECT endpoint,owner,body,watched FROM push_subscriptions').fetchall()
    targets = [(endpoint, owner, raw, *_read_preferences(watched))
               for endpoint, owner, raw, watched in subscriptions]
    # Rechecks cannot bypass the separate publication gates for reports and picks.
    events = [event for event in events if event.get('trigger', event.get('kind')) in DEFAULT_TOPICS]
    slate_failed = False
    if include_slate:
        ids = {key for _, _, _, watched, topics in targets
               if topics.intersection({'research', 'pick'}) for key in watched}
        if ids:
            from .watch_alerts import saved_alerts
            try:
                events.extend(saved_alerts(store, ids, now))
            except Exception:
                # A projection outage must not block existing injury and line alerts.
                slate_failed = True
    sent = failed = attempted = 0
    for event in events:
        league, event_id = event.get('league'), event.get('eventId')
        topic = event.get('trigger', event.get('kind'))
        if (event.get('sample') or league not in LEAGUES or not isinstance(event_id, str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', event_id)
                or topic not in ALERT_TEXT
                or not event.get('generatedAt')):
            continue
        key = hashlib.sha256(json.dumps([league, event_id, topic, event.get('revision', event['generatedAt'])]).encode()).hexdigest()
        for endpoint, owner, raw, watched, topics in targets:
            if attempted >= limit:
                return {'sent': sent, 'failed': failed, **({'slateUnavailable': True} if slate_failed else {})}
            if (topic not in topics or f'{league}:{event_id}' not in watched
                    or not valid_endpoint(endpoint) or not _claim(store, endpoint, key, now)):
                continue
            attempted += 1
            payload = {'title': 'Juju research update', 'body': f"{event.get('away', 'Away')} at {event.get('home', 'Home')} — {ALERT_TEXT[topic]}."[:240],
                       'url': f'/games/{league}/{event_id}', 'tag': f'{league}:{event_id}:{topic}'}
            try:
                status = send(json.loads(raw), payload)
            except Exception:
                status = 0
            if status in (404, 410):
                remove_subscription(store, owner, endpoint)
            if 200 <= status < 300:
                sent += 1
            else:
                failed += 1
    return {'sent': sent, 'failed': failed, **({'slateUnavailable': True} if slate_failed else {})}
