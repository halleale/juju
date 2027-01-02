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

class PasswordAuthTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = {**ENV, 'RESEARCH_DB_PATH': str(Path(self.tmp.name) / 'research.sqlite'),
                    'JUJU_PASSWORD_AUTH_ENABLED':'1',
                    'JUJU_PASSWORD_RECOVERY_REDIRECT_URL':'https://testserver/api/auth/password/callback'}
        self.patch = patch.dict('os.environ', self.env, clear=True)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.provider = patch('backend.email_auth.request_auth')
        self.req = self.provider.start()
        self.addCleanup(self.provider.stop)
        self.c = TestClient(app, base_url='https://testserver')
        self.owner = {'id':OWNER_ID,'email':OWNER,'email_confirmed_at':'2026','is_anonymous':False}
        self.new_password = 'test-only-new-strong-password'
        self.old_password = 'test-only-old-strong-password'

    def login(self, c=None):
        self.req.return_value = {'access_token':'provider-session-not-public','user':self.owner}
        return (c or self.c).post('/api/auth/password/login',json={'email':OWNER,'password':self.old_password})

    def recovery_callback(self):
        self.req.return_value = {}
        return self.c.post('/api/auth/password/request',json={'email':OWNER})

    def test_default_gates_disable_password_and_leave_email_working(self):
        for redirect in ('', 'http://testserver/api/auth/password/callback',
                         'https://testserver/api/auth/password/callback?next=evil',
                         'https://user@testserver/api/auth/password/callback',
                         'https://testserver/incorrect'):
            with self.subTest(redirect=redirect), patch.dict('os.environ', {
                'JUJU_PASSWORD_RECOVERY_REDIRECT_URL':redirect
            }):
                self.assertFalse(self.c.get('/api/auth/status').json()['passwordLoginEnabled'])
                self.assertTrue(self.c.get('/api/auth/status').json()['emailLoginEnabled'])
                self.assertEqual(self.c.post('/api/auth/password/request',json={'email':OWNER}).status_code,503)
                self.assertEqual(self.c.post('/api/auth/password/login',json={'email':OWNER,'password':self.old_password}).status_code,401)
        self.req.assert_not_called()

    def test_password_login_and_owner_pinning(self):
        status=self.c.get('/api/auth/status').json()
        self.assertTrue(status['emailLoginEnabled'])
        self.assertTrue(status['passwordLoginEnabled'])
        self.assertFalse(status['loginEnabled'])
        self.assertFalse(status['passwordRecoveryPending'])
        outsider=self.c.post('/api/auth/password/login',json={'email':'outsider@example.com','password':self.old_password})
        self.req.assert_not_called()
        self.req.return_value=None
        bad=self.c.post('/api/auth/password/login',json={'email':OWNER,'password':self.old_password})
        self.assertEqual((bad.status_code,bad.json()),(outsider.status_code,outsider.json()))
        for changes in ({'id':'wrong-id'},{'email':'wrong@example.com'},
                        {'email_confirmed_at':None},{'is_anonymous':True}):
            self.req.return_value={'access_token':'test','user':{**self.owner,**changes}}
            self.assertEqual(self.c.post('/api/auth/password/login',json={'email':OWNER,'password':self.old_password}).status_code,401)
            self.assertEqual(self.c.get('/api/slate').status_code,401)
        r=self.login()
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.req.call_args.args[:2],('token?grant_type=password',{'email':OWNER,'password':self.old_password}))
        self.assertNotIn('provider-session-not-public',r.text+str(r.headers))
        self.assertIn('HttpOnly',r.headers['set-cookie'])
        self.assertIn('Secure',r.headers['set-cookie'])
        self.assertEqual(self.c.get('/api/auth/status').json()['viewerName'],'alex')
        self.assertEqual(self.c.get('/api/slate').status_code,200)
        self.assertEqual(self.c.post('/api/auth/logout').status_code,200)
        self.assertEqual(self.c.get('/api/slate').status_code,401)

    def test_recovery_pkce_bound_exact_callback_and_revoke_cookies(self):
        from backend.email_auth import RECOVERY_VERIFIER_COOKIE, RECOVERY_CODE_COOKIE
        from urllib.parse import parse_qs,urlsplit
        import hashlib,base64
        old_client=TestClient(app,base_url='https://testserver')
        self.assertEqual(self.login(old_client).status_code,200)
        old_cookie=old_client.cookies.get(COOKIE)
        self.assertEqual(old_client.get('/api/auth/status').json()['viewerName'],'alex')
        self.req.reset_mock()
        stranger=self.c.post('/api/auth/password/request',json={'email':'stranger@example.com'})
        self.req.assert_not_called()
        r=self.recovery_callback()
        self.assertEqual(r.json(),stranger.json())
        self.assertEqual(r.status_code,200)
        path,body,_=self.req.call_args.args
        self.assertEqual(parse_qs(urlsplit(path).query)['redirect_to'],[self.env['JUJU_PASSWORD_RECOVERY_REDIRECT_URL']])
        self.assertEqual(urlsplit(path).path,'recover')
        self.assertEqual(body['email'],OWNER)
        verifier=self.c.cookies.get(RECOVERY_VERIFIER_COOKIE)
        expected=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        self.assertEqual(body['code_challenge'],expected)
        self.assertEqual(body['code_challenge_method'],'s256')
        self.assertIn('HttpOnly',r.headers['set-cookie'])
        self.assertIn('Secure',r.headers['set-cookie'])
        before=self.req.call_count
        other=TestClient(app,base_url='https://testserver')
        self.assertEqual(other.get('/api/auth/password/callback?code=foreign',follow_redirects=False).headers['location'],'/?signin=password_failed')
        self.assertEqual(other.post('/api/auth/password/complete',json={'password':self.new_password}).status_code,400)
        self.assertEqual(self.req.call_count,before)
        redirect=self.c.get('/api/auth/password/callback?code=one-use-code&next=https://evil.example',follow_redirects=False)
        self.assertEqual(redirect.headers['location'],'/?signin=password_reset')
        self.assertEqual(self.c.cookies.get(RECOVERY_CODE_COOKIE),'one-use-code')
        self.assertEqual(self.req.call_count,before)
        self.assertTrue(self.c.get('/api/auth/status').json()['passwordRecoveryPending'])
        self.assertEqual(self.c.post('/api/auth/password/complete',json={'password':'secretshort'}).status_code,422)
        self.assertEqual(self.req.call_count,before)
        self.req.side_effect=[{'access_token':'recovery-token-private','user':self.owner},self.owner]
        done=self.c.post('/api/auth/password/complete',json={'password':self.new_password})
        self.assertEqual(done.status_code,200)
        self.assertEqual(self.req.call_args_list[-2].args[:2],('token?grant_type=pkce',{'auth_code':'one-use-code','code_verifier':verifier}))
        self.assertEqual(self.req.call_args_list[-1].args[:2],('user',{'password':self.new_password}))
        self.assertEqual(self.req.call_args_list[-1].kwargs,{'access_token':'recovery-token-private','method':'PUT'})
        self.assertNotIn('recovery-token-private',done.text+str(done.headers))
        self.assertIsNone(self.c.cookies.get(RECOVERY_CODE_COOKIE))
        self.assertIsNone(self.c.cookies.get(RECOVERY_VERIFIER_COOKIE))
        self.assertEqual(self.c.get('/api/slate').status_code,401)
        self.assertEqual(old_client.cookies.get(COOKIE),old_cookie)
        self.assertEqual(old_client.get('/api/slate').status_code,401)
        before=self.req.call_count
        self.assertEqual(self.c.post('/api/auth/password/complete',json={'password':self.new_password}).status_code,400)
        self.assertEqual(self.req.call_count,before)
        self.req.side_effect=None
        self.req.return_value={'access_token':'new-session','user':self.owner}
        self.assertEqual(self.c.post('/api/auth/password/login',json={'email':OWNER,'password':self.new_password}).status_code,200)
        self.assertEqual(self.c.get('/api/slate').status_code,200)

    def test_cross_origin_requests_blocked_and_invite_requires_verified_owner(self):
        for path,body in [('login',{'email':OWNER,'password':self.old_password}),
                          ('request',{'email':OWNER}),
                          ('complete',{'password':self.new_password,'inviteAccessToken':'fake.header.signature'})]:
            r=self.c.post('/api/auth/password/'+path,json=body,headers={'Origin':'https://evil.example'})
            self.assertEqual(r.status_code,403)
        self.req.assert_not_called()
        token='fake.header.signature'
        for changes in ({'id':'other'},{'email':'other@example.com'},{'email_confirmed_at':None},{'is_anonymous':True}):
            self.req.return_value={**self.owner,**changes}
            r=self.c.post('/api/auth/password/complete',json={'password':self.new_password,'inviteAccessToken':token})
            self.assertEqual(r.status_code,400)
            self.assertEqual(self.req.call_args.args[0],'user')
            self.assertIsNone(self.req.call_args.args[1])
        self.req.side_effect=[self.owner,self.owner]
        r=self.c.post('/api/auth/password/complete',json={'password':self.new_password,'inviteAccessToken':token},
                      headers={'Origin':'https://testserver'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.req.call_args_list[-1].kwargs,{'access_token':token,'method':'PUT'})
        self.assertEqual(self.c.get('/api/slate').status_code,401)
        self.assertNotIn(token,r.text+str(r.headers))
        self.assertTrue(all(not call.args[0].startswith('signup') for call in self.req.call_args_list))

    def test_existing_email_and_google_fallback_when_password_enabled(self):
        self.req.return_value=self.owner
        r=self.c.post('/api/auth/email/link',json={'accessToken':'fake.header.signature'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.c.get('/api/slate').status_code,200)
        self.c.post('/api/auth/logout')
        with patch.dict('os.environ',{'JUJU_GOOGLE_OAUTH_ENABLED':'1','JUJU_GOOGLE_REDIRECT_URL':'https://testserver/api/auth/google/callback'}):
            self.c.get('/api/auth/google/start',follow_redirects=False)
            self.req.return_value={'access_token':'test-private','user':{**self.owner,'identities':[{'provider':'google'}]}}
            r=self.c.get('/api/auth/google/callback?code=valid',follow_redirects=False)
            self.assertEqual(r.headers['location'],'/')
            self.assertEqual(self.c.get('/api/slate').status_code,200)

    def test_epoch_lookup_failure_denies_existing_session(self):
        self.assertEqual(self.login().status_code,200)
        with patch('backend.email_auth.session_store',side_effect=RuntimeError('private failure')):
            r=self.c.get('/api/slate')
            self.assertEqual(r.status_code,503)
            self.assertNotIn('private failure',r.text)
