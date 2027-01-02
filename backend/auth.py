"""Per-user API authentication. Shared service tokens stay server-side."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import re
import secrets

import jwt

TOKEN_PATTERN = re.compile(r'[A-Za-z0-9_-]{32,128}', re.ASCII)
COOKIE = 'juju_session'
JWT_ALG = 'HS256'


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 120_000).hex()
    return f'{salt}${digest}'


def verify_password(password, stored):
    try:
        salt, digest = stored.split('$', 1)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 120_000).hex()
    return hmac.compare_digest(check, digest)


def auth_secret():
    return os.getenv('JUJU_AUTH_SECRET', '').strip()


def issue_token(username, hours=12, method=None, *, epoch=None):
    secret = auth_secret()
    if len(secret) < 32:
        raise ValueError('JUJU_AUTH_SECRET must be at least 32 characters.')
    now = datetime.now(timezone.utc)
    return jwt.encode({'sub': username, 'iat': int(now.timestamp()),
                       'exp': int((now + timedelta(hours=hours)).timestamp()),
                       **({'auth_method': method} if method else {}),
                       **({'auth_epoch': epoch} if epoch is not None else {})}, secret, algorithm=JWT_ALG)


def read_token(token, method=None, *, epoch=None):
    secret = auth_secret()
    if not token or len(secret) < 32:
        return None
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        return None
    if payload.get('auth_method') != method or (epoch is not None and payload.get('auth_epoch') != epoch):
        return None
    username = payload.get('sub')
    return username if isinstance(username, str) and username else None


def gateway_secret():
    return os.getenv('JUJU_GATEWAY_SECRET', '').strip()


def local_auth_mode():
    return os.getenv('JUJU_AUTH_MODE', '').strip().lower() in {'local', 'supabase_otp'}


def gateway_enabled():
    if local_auth_mode():
        return False
    return os.getenv('JUJU_TRUSTED_GATEWAY') == '1' and len(gateway_secret()) >= 32


def gateway_user(request):
    if not gateway_enabled():
        return None
    presented = request.headers.get('X-Juju-Gateway-Secret', '')
    expected = gateway_secret()
    if not presented or not hmac.compare_digest(
        hashlib.sha256(presented.encode()).digest(),
        hashlib.sha256(expected.encode()).digest(),
    ):
        return None
    header = os.getenv('JUJU_AUTH_GATEWAY_HEADER', 'X-Juju-User')
    value = request.headers.get(header, '').strip()
    return value or None


def loopback_dev(request):
    if local_auth_mode():
        return False
    token = os.getenv('JUJU_RESEARCH_SERVICE_TOKEN', '')
    return (not token and os.getenv('RESEARCH_ALLOW_LOOPBACK_DEV') == '1'
            and request.client and request.client.host in {'127.0.0.1', '::1'}
            and not any(h in request.headers for h in
                        ('forwarded', 'x-forwarded-for', 'x-real-ip', 'x-forwarded-host', 'x-forwarded-proto')))


def bearer(request):
    scheme, _, presented = request.headers.get('authorization', '').partition(' ')
    return presented if scheme.lower() == 'bearer' else ''


def cursor_viewer(request):
    if local_auth_mode():
        return None
    from .cursor_identity import identity_headers_present, published_app, read_cursor_identity
    if not published_app() and not identity_headers_present(request):
        return None
    identity = read_cursor_identity(request)
    request.state.cursor_identity = identity
    if identity.get('verified'):
        return identity
    return None


def is_operator(mode, subject):
    """Only the authenticated configured owner or explicit direct dev access.

    Gateway, cursor and service identities may read research, but are not
    interchangeable with the owner account for administrative operations.
    """
    owner = os.getenv('JUJU_OWNER_USER', 'alex').strip() or 'alex'
    return (mode == 'user' and subject == owner) or (mode == 'loopback' and subject == 'local-dev')


def identify(request):
    """Return (mode, subject) or (None, reason)."""
    from .email_auth import configuration, mode as email_mode, password_redirect, session_epoch
    if email_mode():
        config = configuration()
        if not config:
            return None, 'unconfigured'
        token = request.cookies.get(COOKIE, '')
        subject = read_token(token, method='supabase_otp')
        if subject == config[3] and password_redirect():
            # Once password auth is activated, verify the durable session
            # generation on each protected request, not a mutable process cache.
            try:
                subject = read_token(token, method='supabase_otp', epoch=session_epoch(config))
            except Exception:
                return None, 'unconfigured'
        if subject == config[3]:
            return 'user', os.getenv('JUJU_OWNER_USER', 'alex').strip() or 'alex'
        return None, 'required'
    if loopback_dev(request):
        return 'loopback', 'local-dev'
    viewer = cursor_viewer(request)
    if viewer:
        label = viewer.get('name') or viewer.get('email') or viewer.get('sub') or 'viewer'
        return 'cursor', label
    gateway = gateway_user(request)
    if gateway:
        return 'gateway', gateway
    presented = bearer(request)
    service = os.getenv('JUJU_RESEARCH_SERVICE_TOKEN', '')
    if TOKEN_PATTERN.fullmatch(service) and TOKEN_PATTERN.fullmatch(presented) and secrets.compare_digest(service, presented):
        return 'service', 'service'
    from .cursor_identity import published_app
    cookie = request.cookies.get(COOKIE, '')
    username = read_token(presented) or read_token(cookie)
    if username and not published_app():
        return 'user', username
    configured = bool(TOKEN_PATTERN.fullmatch(service) or len(auth_secret()) >= 32 or gateway_enabled()
                      or os.getenv('JUJU_OWNER_PASSWORD') or published_app())
    if not configured:
        return None, 'unconfigured'
    return None, 'required'
