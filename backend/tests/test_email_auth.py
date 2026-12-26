from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.api import app
from backend.auth import COOKIE, issue_token

OWNER = 'owner@example.com'
OWNER_ID = 'aabbccdd-1234-5678-90ab-0123456789ab'
ENV = {
    'JUJU_AUTH_MODE': 'supabase_otp',
    'JUJU_SUPABASE_URL': 'https://testref.supabase.co',
    'JUJU_SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_fixture',
    'JUJU_SUPABASE_OWNER_EMAIL': OWNER, 'JUJU_SUPABASE_OWNER_ID': OWNER_ID,
    'JUJU_AUTH_SECRET': 's' * 40, 'JUJU_OWNER_USER': 'alex',
    'JUJU_OWNER_PASSWORD': 'old-password', 'JUJU_COOKIE_SECURE': '1',
    'RESEARCH_ALLOW_LOOPBACK_DEV': '1', 'JUJU_TRUSTED_GATEWAY': '1',
    'JUJU_GATEWAY_SECRET': 'g' * 40, 'JUJU_RESEARCH_SERVICE_TOKEN': 't' * 40,
    'CURSOR_APP_ID': 'old-app', 'JUJU_HOSTED_WORKER': '0', 'JUJU_SAMPLE_DATA': '0',
}

class EmailLoginTests(TestCase):
    def test_owner_only_email_request_verify_signout_and_no_provider(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {
            **ENV, 'RESEARCH_DB_PATH': str(Path(tmp) / 'research.sqlite')
        }, clear=True), patch('backend.email_auth.request_auth') as req:
            c = TestClient(app, base_url='https://testserver', client=('127.0.0.1', 3))
            status = c.get('/api/auth/status').json()
            self.assertTrue(status['emailLoginEnabled'])
            self.assertFalse(status['loginEnabled'])
            self.assertFalse(status['hostedSignIn'])
            self.assertFalse(status['loopbackDev'])
            self.assertFalse(status['gatewayEnabled'])
            self.assertEqual(c.get('/api/slate', headers={'Authorization': 'Bearer '+'t'*40}).status_code,401)
            self.assertEqual(c.post('/api/auth/login',json={'username':'alex','password':'old-password'}).status_code,401)
            c.cookies.set(COOKIE, issue_token('alex'))
            self.assertEqual(c.get('/api/slate').status_code,401)
            c.cookies.clear()
            self.assertEqual(c.post('/api/auth/email/request',json={'email':'outsider@example.com'}).status_code,200)
            req.assert_not_called()
            req.return_value = {}
            self.assertEqual(c.post('/api/auth/email/request',json={'email':OWNER}).status_code,200)
            self.assertEqual(req.call_args.args[1], {'email':OWNER,'create_user':False})
            req.return_value={'access_token':'test','user':{'id':'other','email':OWNER,'email_confirmed_at':'2026'}}
            self.assertEqual(c.post('/api/auth/email/verify',json={'email':OWNER,'code':'123456'}).status_code,401)
            req.return_value={'access_token':'test','user':{'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026'}}
            response=c.post('/api/auth/email/verify',json={'email':OWNER,'code':'123456'})
            self.assertEqual(response.status_code,200)
            self.assertIn('HttpOnly',response.headers['set-cookie'])
            self.assertIn('Secure',response.headers['set-cookie'])
            self.assertNotIn('test',response.text)
            self.assertEqual(c.get('/api/slate').status_code,200)
            self.assertEqual(c.get('/api/session').json()['mode'],'user')
            self.assertEqual(c.get('/api/auth/status').json()['viewerName'],'alex')
            self.assertEqual(c.post('/api/auth/logout').status_code,200)
            self.assertEqual(c.get('/api/slate').status_code,401)

    def test_missing_configuration_fails_closed(self):
        with patch.dict('os.environ',{**ENV,'JUJU_SUPABASE_OWNER_ID':''},clear=True),patch('backend.email_auth.request_auth') as req:
            c=TestClient(app,base_url='https://testserver')
            self.assertFalse(c.get('/api/auth/status').json()['emailLoginEnabled'])
            self.assertEqual(c.get('/api/slate').status_code,503)
            self.assertEqual(c.post('/api/auth/email/request',json={'email':OWNER}).status_code,503)
            req.assert_not_called()

    def test_magic_link_exchange_requires_verified_pinned_owner(self):
        with patch.dict('os.environ',ENV,clear=True),patch('backend.email_auth.request_auth') as req:
            c=TestClient(app,base_url='https://testserver')
            invalid='not-a-valid-token'
            self.assertEqual(c.post('/api/auth/email/link',json={'accessToken':invalid}).status_code,401)
            req.assert_not_called()
            token='fake.header.signature'
            req.return_value={'id':OWNER_ID,'email':'other@example.com','email_confirmed_at':'2026'}
            self.assertEqual(c.post('/api/auth/email/link',json={'accessToken':token}).status_code,401)
            req.return_value={'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026','is_anonymous':True}
            self.assertEqual(c.post('/api/auth/email/link',json={'accessToken':token}).status_code,401)
            req.return_value={'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026','is_anonymous':False}
            res=c.post('/api/auth/email/link',json={'accessToken':token})
            self.assertEqual(res.status_code,200)
            self.assertEqual(req.call_args.args[0], 'user')
            self.assertEqual(req.call_args.kwargs['access_token'],token)
            self.assertNotIn(token,res.text)
            self.assertIn('HttpOnly',res.headers['set-cookie'])
            self.assertIn('Secure',res.headers['set-cookie'])
            bad=c.post('/api/auth/email/verify',json={'email':OWNER,'code':'secret-excess'})
            self.assertEqual(bad.status_code,422)
            self.assertNotIn('secret-excess',bad.text)
