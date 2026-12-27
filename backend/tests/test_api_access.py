from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.api import app


class ApiAccessTests(TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=str(Path(d.name)/'test.sqlite')

    def test_read_routes_fail_closed_without_server_credentials(self):
        with patch.dict('os.environ',{'RESEARCH_DB_PATH':self.path},clear=True):
            client=TestClient(app)
            self.assertEqual(client.get('/health').json(),{'status':'ok','recommendationsEnabled':False})
            for path in ['/v1/slate','/v1/providers','/v1/research?year=2026','/docs']:
                self.assertEqual(client.get(path).status_code,503)
            self.assertFalse(Path(self.path).exists())

    def test_authenticated_reads_are_not_cached(self):
        token='s'*43
        with patch.dict('os.environ',{'JUJU_RESEARCH_SERVICE_TOKEN':token,'RESEARCH_DB_PATH':self.path},clear=True):
            client=TestClient(app)
            for headers in [{},{'Authorization':'Bearer '+'x'*43},{'Authorization':'Bearer '+token+' extra'}]:
                self.assertEqual(client.get('/v1/slate',headers=headers).status_code,401)
                self.assertFalse(Path(self.path).exists())
            result=client.get('/v1/slate',headers={'Authorization':'Bearer '+token})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.headers['cache-control'],'no-store')
            self.assertEqual(result.json()['status'],'unavailable')

    def test_gateway_header_alone_is_not_identity(self):
        secret = 'g' * 32
        with patch.dict('os.environ', {
            'JUJU_TRUSTED_GATEWAY': '1',
            'JUJU_GATEWAY_SECRET': secret,
            'RESEARCH_DB_PATH': self.path,
        }, clear=True):
            client = TestClient(app)
            spoofed = client.get('/v1/slate', headers={'X-Juju-User': 'alex'})
            self.assertEqual(spoofed.status_code, 401)
            wrong = client.get('/v1/slate', headers={
                'X-Juju-User': 'alex', 'X-Juju-Gateway-Secret': 'x' * 32,
            })
            self.assertEqual(wrong.status_code, 401)
            allowed = client.get('/v1/slate', headers={
                'X-Juju-User': 'alex', 'X-Juju-Gateway-Secret': secret,
            })
            self.assertEqual(allowed.status_code, 200)

    def test_only_explicit_direct_loopback_can_use_development_mode(self):
        with patch.dict('os.environ',{'RESEARCH_ALLOW_LOOPBACK_DEV':'1','RESEARCH_DB_PATH':self.path},clear=True):
            local=TestClient(app,client=('127.0.0.1',1300))
            self.assertEqual(local.get('/v1/slate',headers={'X-Forwarded-For':'127.0.0.1'}).status_code,503)
            remote=TestClient(app,client=('192.0.2.10',1300))
            self.assertEqual(remote.get('/v1/slate',headers={'Host':'localhost'}).status_code,503)
            self.assertEqual(local.get('/v1/slate').status_code,200)


class OperatorAccessTests(TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=str(Path(d.name)/'test.sqlite')
    def test_nonoperator_identities_cannot_access_shared_control_plane(self):
        from backend.auth import issue_token
        env = {'RESEARCH_DB_PATH':self.path, 'JUJU_AUTH_SECRET':'s'*32,
               'JUJU_OWNER_USER':'owner', 'JUJU_RESEARCH_SERVICE_TOKEN':'t'*43,
               'JUJU_TRUSTED_GATEWAY':'1', 'JUJU_GATEWAY_SECRET':'g'*32}
        with patch.dict('os.environ', env, clear=True):
            client = TestClient(app)
            routes = [('GET','/api/ops',None), ('GET','/api/bankroll',None),
                      ('POST','/api/bankroll',{'bankroll':500}),
                      ('POST','/api/learning/promote',{'challengerVersion':'anything','confirm':True}),
                      ('POST','/api/learning/rollback',{'confirm':True})]
            identities = [
                {'Authorization':'Bearer '+issue_token('viewer')},
                {'Authorization':'Bearer '+'t'*43},
                {'X-Juju-User':'owner','X-Juju-Gateway-Secret':'g'*32},
            ]
            for headers in identities:
                for method, path, body in routes:
                    response = client.request(method,path,headers=headers,json=body)
                    self.assertEqual(response.status_code,403,(method,path))
                    self.assertEqual(response.headers['cache-control'],'no-store')
            self.assertFalse(Path(self.path).exists())
            for headers in identities:
                self.assertEqual(client.get('/api/slate',headers=headers).status_code,200)
            owner = {'Authorization':'Bearer '+issue_token('owner')}
            self.assertEqual(client.get('/api/ops',headers=owner).status_code,200)
            self.assertEqual(client.get('/api/bankroll',headers=owner).status_code,200)
            self.assertEqual(client.post('/api/bankroll',headers=owner,json={'bankroll':500}).status_code,200)
            self.assertEqual(client.post('/api/learning/rollback',headers=owner,json={'confirm':False}).status_code,409)
