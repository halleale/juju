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

    def test_google_pkce_owner_only_callback_and_email_fallback(self):
        from urllib.parse import urlsplit, parse_qs
        import base64, hashlib
        from backend.email_auth import GOOGLE_COOKIE
        env={**ENV,'JUJU_GOOGLE_OAUTH_ENABLED':'1',
             'JUJU_GOOGLE_REDIRECT_URL':'https://testserver/api/auth/google/callback'}
        with patch.dict('os.environ',env,clear=True),patch('backend.email_auth.request_auth') as req:
            c=TestClient(app,base_url='https://testserver')
            status=c.get('/api/auth/status').json()
            self.assertTrue(status['googleLoginEnabled'])
            self.assertTrue(status['emailLoginEnabled'])
            self.assertEqual(c.get('/api/slate').status_code,401)
            fail=c.get('/api/auth/google/callback?code=unbound',follow_redirects=False)
            self.assertEqual(fail.headers['location'],'/?signin=google_failed')
            req.assert_not_called()
            start=c.get('/api/auth/google/start?redirect_to=https://attacker.invalid',follow_redirects=False)
            self.assertEqual(start.status_code,303)
            u=urlsplit(start.headers['location'])
            self.assertEqual((u.netloc,u.path),('testref.supabase.co','/auth/v1/authorize'))
            params=parse_qs(u.query)
            self.assertEqual(params['provider'],['google'])
            self.assertEqual(params['redirect_to'],[env['JUJU_GOOGLE_REDIRECT_URL']])
            self.assertEqual(params['code_challenge_method'],['s256'])
            verifier=c.cookies.get(GOOGLE_COOKIE)
            challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            self.assertEqual(params['code_challenge'],[challenge])
            self.assertNotIn(verifier,start.headers['location'])
            self.assertIn('HttpOnly',start.headers['set-cookie'])
            self.assertIn('Secure',start.headers['set-cookie'])
            req.return_value={'access_token':'provider-token-not-exposed','user':{
                'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026',
                'identities':[{'provider':'google'}]}}
            res=c.get('/api/auth/google/callback?code=valid-code',follow_redirects=False)
            self.assertEqual(res.headers['location'],'/')
            self.assertEqual(req.call_args.args[:2],('token?grant_type=pkce',{'auth_code':'valid-code','code_verifier':verifier}))
            self.assertNotIn('provider-token-not-exposed',res.text+str(res.headers))
            self.assertIsNone(c.cookies.get(GOOGLE_COOKIE))
            self.assertEqual(c.get('/api/auth/status').json()['viewerName'],'alex')
            self.assertEqual(c.post('/api/auth/logout').status_code,200)
            self.assertEqual(c.get('/api/slate').status_code,401)
            replay=c.get('/api/auth/google/callback?code=valid-code',follow_redirects=False)
            self.assertEqual(replay.headers['location'],'/?signin=google_failed')
            self.assertEqual(req.call_count,1)

    def test_google_rejects_wrong_id_email_unverified_or_non_google_identity(self):
        env={**ENV,'JUJU_GOOGLE_OAUTH_ENABLED':'1',
             'JUJU_GOOGLE_REDIRECT_URL':'https://testserver/api/auth/google/callback'}
        owner={'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026','identities':[{'provider':'google'}]}
        with patch.dict('os.environ',env,clear=True),patch('backend.email_auth.request_auth') as req:
            c=TestClient(app,base_url='https://testserver')
            for changes in ({'id':'other'},{'email':'other@example.com'},
                            {'email_confirmed_at':None},{'is_anonymous':True},{'identities':[]},
                            {'identities':[{'provider':'email'}]}):
                with self.subTest(changes=changes):
                    c.get('/api/auth/google/start',follow_redirects=False)
                    req.return_value={'access_token':'test','user':{**owner,**changes}}
                    res=c.get('/api/auth/google/callback?code=valid',follow_redirects=False)
                    self.assertEqual(res.headers['location'],'/?signin=google_failed')
                    self.assertEqual(c.get('/api/slate').status_code,401)
            c.get('/api/auth/google/start',follow_redirects=False)
            before=req.call_count
            canceled=c.get('/api/auth/google/callback?error=access_denied&error_description=secret',follow_redirects=False)
            self.assertEqual(canceled.headers['location'],'/?signin=google_failed')
            self.assertNotIn('secret',str(canceled.headers))
            self.assertEqual(req.call_count,before)

    def test_google_unconfigured_and_invalid_callback_fail_closed(self):
        for redirect in ('', 'http://testserver/api/auth/google/callback',
                         'https://testserver/api/auth/google/callback?next=evil',
                         'https://user@testserver/api/auth/google/callback',
                         'https://testserver/other'):
            with self.subTest(redirect=redirect), patch.dict('os.environ',{
                    **ENV,'JUJU_GOOGLE_OAUTH_ENABLED':'1','JUJU_GOOGLE_REDIRECT_URL':redirect
                },clear=True):
                c=TestClient(app,base_url='https://testserver')
                self.assertFalse(c.get('/api/auth/status').json()['googleLoginEnabled'])
                self.assertEqual(c.get('/api/auth/google/start',follow_redirects=False).headers['location'],'/?signin=google_failed')
                self.assertTrue(c.get('/api/auth/status').json()['emailLoginEnabled'])
