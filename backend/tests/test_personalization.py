from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless
import os
import importlib.util

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from backend import personalization as p
from backend.api import app
from backend.auth import issue_token
from backend.store import Store

NOW = datetime(2026, 12, 26, 14, tzinfo=timezone.utc)


def key_pair():
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return p._encode(der), p._encode(public)


def subscription(endpoint='https://fcm.googleapis.com/fcm/send/opaque'):
    return {'endpoint': endpoint, 'keys': {'auth': p._encode(b'a'*16), 'p256dh': key_pair()[1]}}


class PersonalizationTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / 'test.sqlite')

    def test_owner_uses_stable_subject_not_display_name(self):
        self.assertIsNone(p.owner_key({'mode':'service','subject':'service'}))
        self.assertIsNone(p.owner_key({'mode':'cursor','subject':'Alex'}, {'verified':True,'kind':'key','sub':'key:one'}))
        self.assertNotEqual(p.owner_key({'mode':'cursor','subject':'Alex'}, {'verified':True,'kind':'person','sub':'user:one'}),
                            p.owner_key({'mode':'cursor','subject':'Alex'}, {'verified':True,'kind':'person','sub':'user:two'}))
        self.assertNotEqual(p.owner_key({'mode':'user','subject':'Alex'}), p.owner_key({'mode':'gateway','subject':'Alex'}))

    def test_history_scoped_bounded_and_clearable(self):
        reply = {'answer':'Saved answer','citations':[],'recommendationsEnabled':False,'demoFixtures':False}
        for i in range(20):
            p.append_turn(self.store, 'a', 'nfl:event', str(i), reply)
        self.assertEqual(len(p.history(self.store,'a','nfl:event')), 16)
        self.assertEqual(p.history(self.store,'a','nfl:event')[0]['question'], '4')
        self.assertEqual(p.history(self.store,'b','nfl:event'), [])
        self.assertEqual(p.history(self.store,'a','nba:event'), [])
        p.clear_history(self.store,'b','nfl:event')
        self.assertEqual(len(p.history(self.store,'a','nfl:event')),16)
        p.clear_history(self.store,'a','nfl:event')
        self.assertEqual(p.history(self.store,'a','nfl:event'),[])

    def test_push_config_derives_public_key_without_exposing_secret(self):
        private, public = key_pair()
        with mock.patch.dict(os.environ, {'JUJU_PUSH_PRIVATE_KEY':private,'JUJU_PUSH_SUBJECT':'mailto:ops@example.com'}):
            self.assertEqual(p.push_config(), {'enabled':True,'publicKey':public})
        with mock.patch.dict(os.environ, {'JUJU_PUSH_PRIVATE_KEY':'wrong','JUJU_PUSH_SUBJECT':'mailto:ops@example.com'}):
            self.assertFalse(p.push_config()['enabled'])

    def test_endpoints_and_keys_are_validated(self):
        for uri in ('http://fcm.googleapis.com/fcm/send/x','https://fcm.googleapis.com.evil.test/a','https://127.0.0.1/a','https://fcm.googleapis.com@evil.test/a','https://web.push.apple.com:444/a'):
            self.assertFalse(p.valid_endpoint(uri),uri)
        for uri in ('https://fcm.googleapis.com/fcm/send/x','https://updates.push.services.mozilla.com/wpush/v2/x','https://web.push.apple.com/x'):
            self.assertTrue(p.valid_endpoint(uri),uri)
        with self.assertRaises(ValueError):
            p.validate_subscription({'endpoint':'https://fcm.googleapis.com/x','keys':{'auth':'bad','p256dh':'bad'}})
        with self.assertRaises(ValueError):
            p.save_subscription(self.store,'a',subscription(),['bad'])

    def test_dispatch_only_watched_material_events_once_and_prune_expired(self):
        sub = subscription()
        other = subscription('https://web.push.apple.com/other')
        p.save_subscription(self.store,'a',sub,['nfl:x'])
        p.save_subscription(self.store,'b',other,['nba:y'])
        self.assertFalse(p.update_watches(self.store,'b',sub['endpoint'],['nba:y']))
        events = [{'league':'nfl','eventId':'x','kind':'line_move','trigger':'line_move','generatedAt':NOW.isoformat(),'away':'A','home':'B'},
                  {'league':'nba','eventId':'y','kind':'scheduled_window','generatedAt':NOW.isoformat()},
                  {'league':'nba','eventId':'y','kind':'injury_flip','generatedAt':NOW.isoformat(),'sample':True}]
        sender = mock.Mock(return_value=201)
        with mock.patch.object(p, 'push_config', return_value={'enabled':True}):
            self.assertEqual(p.notify_matches(self.store,events,NOW,sender),{'sent':1,'failed':0})
            self.assertEqual(p.notify_matches(self.store,events,NOW,sender),{'sent':0,'failed':0})
            self.assertEqual(sender.call_count,1)
            self.assertEqual(sender.call_args.args[1]['url'],'/games/nfl/x')
            later = {**events[0],'generatedAt':'2026-12-26T15:00:00Z'}
            sender.return_value=410
            self.assertEqual(p.notify_matches(self.store,[later],NOW,sender),{'sent':0,'failed':1})
            self.assertFalse(p.update_watches(self.store,'a',sub['endpoint'],[]))

    def test_api_memory_and_push_subject_isolation(self):
        secret='x'*40
        with mock.patch.dict(os.environ, {'JUJU_AUTH_SECRET':secret,'RESEARCH_ALLOW_LOOPBACK_DEV':'0','JUJU_RESEARCH_SERVICE_TOKEN':'','CURSOR_APP_ID':'','JUJU_OWNER_PASSWORD':'','JUJU_TRUSTED_GATEWAY':'0'}), mock.patch('backend.api.store',return_value=self.store):
            client=TestClient(app)
            a={'Authorization':'Bearer '+issue_token('a')}
            b={'Authorization':'Bearer '+issue_token('b')}
            self.assertEqual(client.get('/api/ask/history').status_code,401)
            reply=client.post('/api/ask',json={'question':'What is on the slate?','remember':True},headers=a)
            self.assertEqual(reply.status_code,200,reply.text)
            self.assertTrue(reply.json()['memoryEnabled'])
            self.assertFalse(reply.json()['recommendationsEnabled'])
            self.assertEqual(len(client.get('/api/ask/history',headers=a).json()['turns']),1)
            self.assertEqual(client.get('/api/ask/history',headers=b).json()['turns'],[])
            self.assertEqual(client.post('/api/ask/clear',headers=b,json={}).status_code,200)
            self.assertEqual(len(client.get('/api/ask/history',headers=a).json()['turns']),1)
            self.assertEqual(client.post('/api/ask/clear',headers=a,json={}).json()['turns'],[])
            with mock.patch.object(p,'push_config',return_value={'enabled':True,'publicKey':'public'}):
                sub=subscription()
                self.assertEqual(client.post('/api/push/subscribe',headers=a,json={'subscription':sub,'watched':['nfl:x']}).status_code,200)
                self.assertFalse(client.post('/api/push/watches',headers=b,json={'endpoint':sub['endpoint'],'watched':['nba:y']}).json()['ok'])
                client.post('/api/push/unsubscribe',headers=b,json={'endpoint':sub['endpoint']})
                self.assertTrue(client.post('/api/push/watches',headers=a,json={'endpoint':sub['endpoint'],'watched':['nfl:y']}).json()['ok'])

    def test_followup_resolves_prior_matchup_but_prediction_remains_gated(self):
        from backend.ask import answer
        row={'eventId':'x','league':'nfl','home':'Baltimore Ravens','away':'Cincinnati Bengals',
             'featuredOffer':{'selection':'Baltimore Ravens','line':0,'odds':-110,'bookKey':'test'}}
        board={'leagues':{'nfl':{'games':[row]}}}
        past=[{'question':'Baltimore Ravens context','reply':{'game':{'eventId':'x','league':'nfl'}}}]
        with mock.patch('backend.ask.slate',return_value=board), mock.patch('backend.ask._maybe_llm',return_value=None), mock.patch('backend.ask._game_answer',return_value={'answer':'grounded'}) as reply:
            self.assertEqual(answer(self.store,'What about their injuries?',history=past),{'answer':'grounded'})
            self.assertEqual(reply.call_args.args[0],row)
            blocked=answer(self.store,'Who will win?',history=past)
            self.assertFalse(blocked['recommendationsEnabled'])
            self.assertIn('cannot give a pick',blocked['answer'])

    @skipUnless(importlib.util.find_spec('pywebpush'), 'pywebpush not installed')
    def test_real_push_library_encrypts_without_following_redirects(self):
        import requests
        private, public = key_pair()
        response = requests.Response()
        response.status_code=201
        response._content=b''
        with mock.patch.dict(os.environ, {'JUJU_PUSH_PRIVATE_KEY':private,'JUJU_PUSH_SUBJECT':'mailto:ops@example.com'}), mock.patch.object(requests.Session,'post',return_value=response) as post:
            self.assertEqual(p._send(subscription(),{'body':'private research update'}),201)
            self.assertTrue(post.called)
            self.assertFalse(post.call_args.kwargs['allow_redirects'])
            headers = post.call_args.kwargs['headers']
            self.assertEqual(headers.get('content-encoding'),'aes128gcm')
            self.assertNotIn(b'private research update',post.call_args.kwargs['data'])

    @skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'PostgreSQL URL not configured')
    def test_postgres_personalization_migration(self):
        import secrets
        store=Store(url=os.environ['JUJU_TEST_DATABASE_URL'])
        owner=secrets.token_hex(16)
        p.append_turn(store,owner,'all:','context',{'answer':'saved','citations':[]})
        self.assertEqual(p.history(store,owner,'all:')[0]['question'],'context')
        p.clear_history(store,owner,'all:')
        self.assertEqual(p.history(store,owner,'all:'),[])
