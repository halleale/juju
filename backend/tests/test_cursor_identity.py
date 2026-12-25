from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
import json
import os

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from backend.cursor_identity import verify_cursor_identity_headers, verify_cursor_identity_token


def _b64url_uint(value):
    raw = value.to_bytes((value.bit_length() + 7) // 8, 'big')
    import base64
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


class IdentityIssuer:
    def __init__(self):
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = self.private_key.public_key().public_numbers()
        self.kid = 'test-kid'
        self.jwks = {'keys': [{
            'kty': 'RSA', 'kid': self.kid, 'alg': 'RS256', 'use': 'sig',
            'n': _b64url_uint(public.n), 'e': _b64url_uint(public.e),
        }]}
        issuer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(issuer.jwks).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.url = f'http://{host}:{port}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def token(self, app_id='app_test', **claims):
        now = datetime.now(timezone.utc)
        payload = {
            'iss': self.url,
            'aud': app_id,
            'sub': 'user:213002358',
            'email': 'viewer@example.com',
            'email_verified': True,
            'name': 'Alex Hallenbeck',
            'idp': {'provider': 'cursor', 'sub': '213002358'},
            'app_visibility': 'private',
            'kind': 'person',
            'ver': 2,
            'iat': int(now.timestamp()),
            'nbf': int(now.timestamp()),
            'exp': int((now + timedelta(minutes=5)).timestamp()),
        }
        payload.update(claims)
        return jwt.encode(payload, self.private_key, algorithm='RS256', headers={'kid': self.kid})


class CursorIdentityTests(TestCase):
    def setUp(self):
        self.issuer = IdentityIssuer()
        self.addCleanup(self.issuer.close)
        self.env = {
            'CURSOR_APP_ID': 'app_test',
            'CURSOR_APP_IDENTITY_ISSUER': self.issuer.url,
            'VERCEL': '1',
        }

    def test_python_verifier_accepts_a_signed_private_viewer(self):
        token = self.issuer.token()
        with patch.dict('os.environ', self.env, clear=False):
            identity = verify_cursor_identity_token(token, 'v2')
        self.assertTrue(identity['verified'])
        self.assertEqual(identity['name'], 'Alex Hallenbeck')
        self.assertEqual(identity['kind'], 'person')
        self.assertNotIn('token', identity)

    def test_python_verifier_reads_the_v2_header(self):
        token = self.issuer.token()
        with patch.dict('os.environ', self.env, clear=False):
            identity = verify_cursor_identity_headers({'x-cursor-identity-v2': token})
        self.assertTrue(identity['verified'])
        self.assertEqual(identity['email'], 'viewer@example.com')

    def test_published_api_accepts_a_signed_viewer_without_node(self):
        token = self.issuer.token()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dist = Path(temp.name) / 'dist'
        (dist / 'assets').mkdir(parents=True)
        (dist / 'index.html').write_text('<!doctype html><title>Juju</title><div id="root"></div>', encoding='utf-8')
        env = {
            **self.env,
            'PATH': '/usr/bin:/bin',
            'RESEARCH_DB_PATH': str(Path(temp.name) / 'hosted.sqlite'),
            'JUJU_WEB_DIST': str(dist),
            'JUJU_SAMPLE_DATA': '1',
            'JUJU_HOSTED_WORKER': '0',
        }
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            client = TestClient(app)
            home = client.get('/')
            self.assertEqual(home.status_code, 200)
            self.assertIn('Juju', home.text)
            denied = client.get('/api/slate')
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.headers['content-type'].split(';')[0], 'application/json')
            slate = client.get('/api/slate', headers={'x-cursor-identity-v2': token})
            self.assertEqual(slate.status_code, 200)
            self.assertEqual(slate.headers['content-type'].split(';')[0], 'application/json')
            self.assertIn('leagues', slate.json())
            session = client.get('/api/session', headers={'x-cursor-identity-v2': token})
            self.assertEqual(session.status_code, 200)
            self.assertEqual(session.json()['mode'], 'cursor')
            self.assertEqual(session.json()['name'], 'Alex Hallenbeck')

    def test_vercel_rewrites_keep_api_paths_on_the_python_app(self):
        vercel = json.loads(Path(__file__).resolve().parents[2].joinpath('vercel.json').read_text())
        sources = [rule['source'] for rule in vercel.get('rewrites', [])]
        destinations = [rule['destination'] for rule in vercel.get('rewrites', [])]
        self.assertNotIn('/app', destinations)
        self.assertTrue(any('api/' in source for source in sources))
