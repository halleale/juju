"""Read the Grok Build signed-in viewer through the generated helper."""
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'cursor-identity.mjs'
LOADER = ROOT / 'scripts' / 'register-ts-loader.mjs'


def published_app():
    return bool(os.getenv('CURSOR_APP_ID', '').strip())


def identity_headers_present(request):
    headers = request.headers
    return 'x-cursor-identity-v2' in headers or 'x-cursor-identity' in headers


def read_cursor_identity(request):
    """Return a safe identity dict. Never include the raw token."""
    if not SCRIPT.exists():
        return {'verified': False, 'reason': 'helper_missing'}
    headers = {key.lower(): value for key, value in request.headers.items()}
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
