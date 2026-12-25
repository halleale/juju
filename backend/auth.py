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


def issue_token(username, hours=12):
    secret = auth_secret()
    if len(secret) < 32:
        raise ValueError('JUJU_AUTH_SECRET must be at least 32 characters.')
    now = datetime.now(timezone.utc)
    return jwt.encode({'sub': username, 'iat': int(now.timestamp()),
                       'exp': int((now + timedelta(hours=hours)).timestamp())}, secret, algorithm=JWT_ALG)


def read_token(token):
    secret = auth_secret()
    if not token or len(secret) < 32:
        return None
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        return None
    username = payload.get('sub')
    return username if isinstance(username, str) and username else None


def gateway_user(request):
    if os.getenv('JUJU_TRUSTED_GATEWAY') != '1':
        return None
    header = os.getenv('JUJU_AUTH_GATEWAY_HEADER', 'X-Juju-User')
    value = request.headers.get(header, '').strip()
    return value or None


def loopback_dev(request):
    token = os.getenv('JUJU_RESEARCH_SERVICE_TOKEN', '')
    return (not token and os.getenv('RESEARCH_ALLOW_LOOPBACK_DEV') == '1'
            and request.client and request.client.host in {'127.0.0.1', '::1'}
            and not any(h in request.headers for h in
                        ('forwarded', 'x-forwarded-for', 'x-real-ip', 'x-forwarded-host', 'x-forwarded-proto')))


def bearer(request):
    scheme, _, presented = request.headers.get('authorization', '').partition(' ')
    return presented if scheme.lower() == 'bearer' else ''


def identify(request):
    """Return (mode, subject) or (None, reason)."""
    if loopback_dev(request):
        return 'loopback', 'local-dev'
    gateway = gateway_user(request)
    if gateway:
        return 'gateway', gateway
    presented = bearer(request)
    service = os.getenv('JUJU_RESEARCH_SERVICE_TOKEN', '')
    if TOKEN_PATTERN.fullmatch(service) and TOKEN_PATTERN.fullmatch(presented) and secrets.compare_digest(service, presented):
        return 'service', 'service'
    cookie = request.cookies.get(COOKIE, '')
    username = read_token(presented) or read_token(cookie)
    if username:
        return 'user', username
    configured = bool(TOKEN_PATTERN.fullmatch(service) or len(auth_secret()) >= 32 or os.getenv('JUJU_TRUSTED_GATEWAY') == '1'
                      or os.getenv('JUJU_OWNER_PASSWORD'))
    if not configured:
        return None, 'unconfigured'
    return None, 'required'
