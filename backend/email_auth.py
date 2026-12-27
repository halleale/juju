"""Owner-only Supabase email sign-in; tokens are never stored by the web UI."""
import base64
import hashlib
import json
import os
import re
import secrets
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlencode, urlsplit

from .auth import auth_secret


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def mode():
    return os.getenv('JUJU_AUTH_MODE', '').strip().lower() == 'supabase_otp'


def configuration():
    origin = os.getenv('JUJU_SUPABASE_URL', '').strip().rstrip('/')
    key = os.getenv('JUJU_SUPABASE_PUBLISHABLE_KEY', '').strip()
    email = os.getenv('JUJU_SUPABASE_OWNER_EMAIL', '').strip().lower()
    owner_id = os.getenv('JUJU_SUPABASE_OWNER_ID', '').strip().lower()
    try:
        owner_id = str(uuid.UUID(owner_id))
    except ValueError:
        return None
    if (not re.fullmatch(r'https://[a-z0-9]+\.supabase\.co', origin)
            or not key.startswith('sb_publishable_')
            or not email or '@' not in email or len(auth_secret()) < 32):
        return None
    return origin, key, email, owner_id


def request_auth(path, body, config, access_token=None):
    # Only send requests to this operator-configured HTTPS Supabase project;
    # never redirect OTPs or credentials elsewhere.
    origin, key, _, _ = config
    headers = {'apikey': key, 'Content-Type': 'application/json'}
    if access_token:
        headers['Authorization'] = 'Bearer ' + access_token
    req = Request(origin + '/auth/v1/' + path, method='GET' if body is None else 'POST',
                  data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        with build_opener(NoRedirect()).open(req, timeout=10) as response:
            return json.loads(response.read(256_000))
    except (HTTPError, URLError, OSError, ValueError):
        return None


def send_code(email, config):
    if email.strip().lower() != config[2]:
        return False
    result = request_auth('otp', {'email': config[2], 'create_user': False}, config)
    return isinstance(result, dict)


def verify_code(email, code, config):
    if email.strip().lower() != config[2] or not re.fullmatch(r'[0-9]{6}', code):
        return False
    result = request_auth('verify', {'email': config[2], 'token': code, 'type': 'email'}, config)
    if not isinstance(result, dict) or not result.get('access_token'):
        return False
    user = result.get('user')
    return is_owner(user, config)


def is_owner(user, config):
    if not isinstance(user, dict):
        return False
    return (str(user.get('id', '')).lower() == config[3]
            and str(user.get('email', '')).strip().lower() == config[2]
            and user.get('email_confirmed_at') is not None
            and user.get('is_anonymous') is not True)


def verify_link(access_token, config):
    # Supabase's default magic-link email returns a token in the URL
    # fragment. Exchange it for a Juju cookie only after the project's
    # Auth service validates the bearer token and returns the pinned owner.
    if not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', access_token) or len(access_token) > 8192:
        return False
    return is_owner(request_auth('user', None, config, access_token=access_token), config)

# Google OAuth uses the same pre-provisioned owner and the same Juju session.
GOOGLE_COOKIE = '__Host-juju_google_pkce'
GOOGLE_CALLBACK = '/api/auth/google/callback'
GOOGLE_TTL = 600


def google_redirect():
    """An explicit operator-owned callback, never a request-derived URL."""
    if os.getenv('JUJU_GOOGLE_OAUTH_ENABLED') != '1' or not mode() or not configuration():
        return None
    value = os.getenv('JUJU_GOOGLE_REDIRECT_URL', '').strip()
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in (None, 443) or parsed.path != GOOGLE_CALLBACK
                or parsed.query or parsed.fragment or value != f'https://{parsed.netloc}{GOOGLE_CALLBACK}'):
            return None
    except ValueError:
        return None
    return value


def google_authorize(config, redirect):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    query = urlencode({'provider': 'google', 'redirect_to': redirect,
                       'code_challenge': challenge, 'code_challenge_method': 's256',
                       'prompt': 'select_account', 'scopes': 'openid email profile'})
    return config[0] + '/auth/v1/authorize?' + query, verifier


def verify_google(code, verifier, config):
    if not re.fullmatch(r'[A-Za-z0-9._~-]{1,2048}', code or '') or not re.fullmatch(
            r'[A-Za-z0-9._~-]{43,128}', verifier or ''):
        return False
    result = request_auth('token?grant_type=pkce', {'auth_code': code, 'code_verifier': verifier}, config)
    if not isinstance(result, dict) or not result.get('access_token'):
        return False
    # Trust provider identity returned by the pinned project's Auth service,
    # never browser metadata or an unverified client-side email.
    user = result.get('user')
    return is_owner(user, config) and any(
        isinstance(identity, dict) and identity.get('provider') == 'google'
        for identity in (user.get('identities') or []))
