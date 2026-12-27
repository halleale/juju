"""Read the Grok Build signed-in viewer. Never include the raw token."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import jwt
from jwt import PyJWK

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'cursor-identity.mjs'
LOADER = ROOT / 'scripts' / 'register-ts-loader.mjs'
DEFAULT_ISSUER = 'https://api.cursor.com/apps/identity'
IDENTITY_VERSION = 2
CLOCK_TOLERANCE_SECONDS = 60
JWKS_TIMEOUT_SECONDS = 5
_JWKS_CACHE = {}


def published_app():
    if os.getenv('JUJU_AUTH_MODE', '').strip().lower() in {'local', 'supabase_otp'}:
        return False
    return bool(os.getenv('CURSOR_APP_ID', '').strip())


def identity_headers_present(request):
    headers = request.headers
    return 'x-cursor-identity-v2' in headers or 'x-cursor-identity' in headers


def read_cursor_identity(request):
    """Return a safe identity dict. Never include the raw token."""
    headers = {key.lower(): value for key, value in request.headers.items()}
    helper = _read_with_node_helper(headers)
    if helper.get('verified') or helper.get('reason') not in {
        'helper_missing', 'helper_unavailable', 'helper_failed',
    }:
        return helper
    return verify_cursor_identity_headers(headers)


def verify_cursor_identity_headers(headers):
    """Verify Grok Build identity headers in-process for the Python runtime."""
    token = (headers.get('x-cursor-identity-v2') or '').strip()
    source = 'v2'
    if not token:
        token = (headers.get('x-cursor-identity') or '').strip()
        source = 'person'
    if not token:
        if published_app() or os.getenv('VERCEL', '').strip():
            return {'verified': False, 'reason': 'missing_header'}
        return {'verified': False, 'reason': 'missing_header'}
    return verify_cursor_identity_token(token, source)


def verify_cursor_identity_token(token, source='v2'):
    app_id = os.getenv('CURSOR_APP_ID', '').strip()
    if not app_id:
        return {'verified': False, 'reason': 'app_id_unset'}
    if not isinstance(token, str) or token.count('.') != 2:
        return {'verified': False, 'reason': 'malformed_token'}
    issuer = (os.getenv('CURSOR_APP_IDENTITY_ISSUER', '').strip() or DEFAULT_ISSUER).rstrip('/')
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        return {'verified': False, 'reason': 'malformed_token'}
    if header.get('alg') != 'RS256':
        return {'verified': False, 'reason': 'malformed_token'}
    try:
        key = _signing_key(issuer, header.get('kid'))
    except URLError:
        return {'verified': False, 'reason': 'issuer_unreachable'}
    except Exception:
        return {'verified': False, 'reason': 'issuer_unreachable'}
    if key is None:
        return {'verified': False, 'reason': 'unknown_key'}
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=['RS256'],
            audience=app_id,
            issuer=issuer,
            leeway=CLOCK_TOLERANCE_SECONDS,
        )
    except jwt.ExpiredSignatureError:
        return {'verified': False, 'reason': 'expired'}
    except jwt.InvalidAudienceError:
        return {'verified': False, 'reason': 'wrong_audience'}
    except jwt.InvalidIssuerError:
        return {'verified': False, 'reason': 'wrong_issuer'}
    except jwt.InvalidSignatureError:
        return {'verified': False, 'reason': 'bad_signature'}
    except jwt.PyJWTError:
        return {'verified': False, 'reason': 'invalid_claims'}
    return _identity_from_claims(claims, source)


def _read_with_node_helper(headers):
    if not SCRIPT.exists():
        return {'verified': False, 'reason': 'helper_missing'}
    if not shutil.which('node'):
        return {'verified': False, 'reason': 'helper_unavailable'}
    try:
        completed = subprocess.run(
            ['node', '--experimental-strip-types', '--import', str(LOADER), str(SCRIPT)],
            input=json.dumps(headers),
            capture_output=True,
            text=True,
            timeout=8,
            cwd=str(ROOT),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {'verified': False, 'reason': 'helper_unavailable'}
    if completed.returncode != 0:
        return {'verified': False, 'reason': 'helper_failed'}
    try:
        payload = json.loads(completed.stdout or '{}')
    except json.JSONDecodeError:
        return {'verified': False, 'reason': 'helper_failed'}
    if not isinstance(payload, dict):
        return {'verified': False, 'reason': 'helper_failed'}
    payload.pop('token', None)
    payload.pop('claims', None)
    return payload


def _signing_key(issuer, kid):
    keys = _jwks(issuer)
    if kid:
        jwk = keys.get(kid)
        return PyJWK.from_dict(jwk).key if jwk else None
    if len(keys) == 1:
        return PyJWK.from_dict(next(iter(keys.values()))).key
    return None


def _jwks(issuer):
    cached = _JWKS_CACHE.get(issuer)
    now = time.time()
    if cached and now - cached['fetched_at'] < 300:
        return cached['keys']
    request = Request(f'{issuer}/keys', headers={'Accept': 'application/json'})
    with urlopen(request, timeout=JWKS_TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read().decode('utf-8'))
    keys = {}
    for jwk in payload.get('keys') or []:
        if not isinstance(jwk, dict):
            continue
        if jwk.get('kty') != 'RSA' or not isinstance(jwk.get('kid'), str):
            continue
        if jwk.get('alg') not in (None, 'RS256') or jwk.get('use') not in (None, 'sig'):
            continue
        keys[jwk['kid']] = jwk
    _JWKS_CACHE[issuer] = {'fetched_at': now, 'keys': keys}
    return keys


def _identity_from_claims(claims, source):
    sub = claims.get('sub')
    exp = claims.get('exp')
    email = claims.get('email')
    email_verified = claims.get('email_verified')
    name = claims.get('name')
    idp = claims.get('idp')
    app_visibility = claims.get('app_visibility')
    if (
        not isinstance(sub, str)
        or not isinstance(exp, (int, float))
        or not isinstance(email, str)
        or not isinstance(email_verified, bool)
        or not isinstance(name, str)
        or not isinstance(idp, dict)
        or idp.get('provider') != 'cursor'
        or not isinstance(idp.get('sub'), str)
    ):
        return {'verified': False, 'reason': 'invalid_claims'}
    person_format = source == 'person' or (
        source == 'forwarded' and claims.get('ver') is None and claims.get('kind') is None
    )
    kind = claims.get('kind')
    if person_format:
        if kind not in (None, 'person'):
            return {'verified': False, 'reason': 'invalid_claims'}
        kind = 'person'
    elif claims.get('ver') != IDENTITY_VERSION:
        return {'verified': False, 'reason': 'invalid_claims'}
    elif kind not in {'person', 'key'}:
        return {'verified': False, 'reason': 'invalid_claims'}
    if kind == 'person' and not sub.startswith('user:'):
        return {'verified': False, 'reason': 'invalid_claims'}
    if kind == 'key' and (email != '' or email_verified is not False):
        return {'verified': False, 'reason': 'invalid_claims'}
    if app_visibility not in {'private', 'team', 'public'}:
        return {'verified': False, 'reason': 'invalid_claims'}
    return {
        'verified': True,
        'sub': sub,
        'email': email,
        'name': name,
        'kind': kind,
        'appVisibility': app_visibility,
        'simulated': False,
        'stage': 'preview' if claims.get('stage') == 'preview' else 'production',
    }
