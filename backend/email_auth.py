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


def request_auth(path, body, config, access_token=None, *, method=None):
    # Only send requests to this operator-configured HTTPS Supabase project;
    # never redirect OTPs or credentials elsewhere.
    origin, key, _, _ = config
    headers = {'apikey': key, 'Content-Type': 'application/json'}
    if access_token:
        headers['Authorization'] = 'Bearer ' + access_token
    req = Request(origin + '/auth/v1/' + path, method=method or ('GET' if body is None else 'POST'),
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


def exact_redirect(flag, variable, callback):
    """An explicit operator-owned callback, never a request-derived URL."""
    if os.getenv(flag) != '1' or not mode() or not configuration():
        return None
    value = os.getenv(variable, '').strip()
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in (None, 443) or parsed.path != callback
                or parsed.query or parsed.fragment or value != f'https://{parsed.netloc}{callback}'):
            return None
    except ValueError:
        return None
    return value


def google_redirect():
    return exact_redirect('JUJU_GOOGLE_OAUTH_ENABLED', 'JUJU_GOOGLE_REDIRECT_URL', GOOGLE_CALLBACK)


def new_pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    return verifier, challenge


def google_authorize(config, redirect):
    verifier, challenge = new_pkce()
    query = urlencode({'provider': 'google', 'redirect_to': redirect,
                       'code_challenge': challenge, 'code_challenge_method': 's256',
                       'prompt': 'select_account', 'scopes': 'openid email profile'})
    return config[0] + '/auth/v1/authorize?' + query, verifier


def valid_pkce(code, verifier):
    return bool(re.fullmatch(r'[A-Za-z0-9._~-]{1,2048}', code or '') and re.fullmatch(
        r'[A-Za-z0-9._~-]{43,128}', verifier or ''))


def exchange_pkce(code, verifier, config):
    if not valid_pkce(code, verifier):
        return None
    result = request_auth('token?grant_type=pkce', {'auth_code': code, 'code_verifier': verifier}, config)
    if not isinstance(result, dict) or not result.get('access_token') or not is_owner(result.get('user'), config):
        return None
    return result


def verify_google(code, verifier, config):
    result = exchange_pkce(code, verifier, config)
    if not result:
        return False
    # Trust provider identity returned by the pinned project's Auth service,
    # never browser metadata or an unverified client-side email.
    return any(isinstance(identity, dict) and identity.get('provider') == 'google'
               for identity in (result['user'].get('identities') or []))


# Password features are deliberately a separate, opt-in owner-only surface.
RECOVERY_VERIFIER_COOKIE = '__Host-juju_recovery_pkce'
RECOVERY_CODE_COOKIE = '__Host-juju_recovery_code'
RECOVERY_CALLBACK = '/api/auth/password/callback'
RECOVERY_VERIFIER_TTL = 3600
RECOVERY_CODE_TTL = 300


def password_redirect():
    return exact_redirect('JUJU_PASSWORD_AUTH_ENABLED', 'JUJU_PASSWORD_RECOVERY_REDIRECT_URL',
                          RECOVERY_CALLBACK)


def password_origin():
    redirect = password_redirect()
    return redirect.removesuffix(RECOVERY_CALLBACK) if redirect else None


def valid_password(password):
    # Supabase may enforce additional strength or leak checks; it remains the
    # authority. This minimum is enforced server-side as well as in the UI.
    return isinstance(password, str) and 12 <= len(password) <= 128


def verify_password_login(email, password, config):
    if email.strip().lower() != config[2] or not 1 <= len(password) <= 128:
        return False
    result = request_auth('token?grant_type=password', {'email': config[2], 'password': password}, config)
    return (isinstance(result, dict) and bool(result.get('access_token'))
            and is_owner(result.get('user'), config))


def send_recovery(email, config, redirect):
    verifier, challenge = new_pkce()
    # Return a verifier even for other addresses: no admission, no email to
    # unknown accounts, and the same outward receipt/cookie shape.
    if email.strip().lower() == config[2]:
        request_auth('recover?' + urlencode({'redirect_to': redirect}),
                     {'email': config[2], 'code_challenge': challenge,
                      'code_challenge_method': 's256'}, config)
    return verifier


def recovery_access_token(code, verifier, config):
    result = exchange_pkce(code, verifier, config)
    return result['access_token'] if result else None


def invitation_access_token(access_token, config):
    # An admin-issued invite verifies email at Supabase before returning this
    # bearer. Even with a valid token, an unknown UUID/email can never enroll.
    return access_token if verify_link(access_token, config) else None


def update_password(access_token, password, config):
    if not access_token or not valid_password(password):
        return False
    user = request_auth('user', {'password': password}, config,
                        access_token=access_token, method='PUT')
    return is_owner(user, config)

def session_store():
    from .store import open_store
    return open_store(initialize=os.getenv('JUJU_RUNTIME_ROLE') != 'web')


def session_epoch(config, db=None):
    db = db if db is not None else session_store()
    record = db.latest('auth-session-epoch', config[3])
    if record is None:
        return 'initial'
    value = record.get('data', {}).get('epoch')
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Invalid authentication generation.')
    return value


def revoke_juju_sessions(config, db):
    from .store import utcnow
    db.save('auth-session-epoch', config[3], {'epoch': secrets.token_hex(32)}, utcnow())
