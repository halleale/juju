from contextlib import asynccontextmanager
from datetime import timedelta
import os
import logging
from time import perf_counter
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.analysis import analysis, holdouts
from backend.ask import answer as ask_juju
from backend.auth import COOKIE, gateway_enabled, hash_password, identify, is_operator, issue_token, verify_password, local_auth_mode
from backend import email_auth, archive_form, season_comparison
from backend.bankroll import load_settings, save_settings
from backend.briefing import public_findings
from backend.learning import learning_payload, promote, rollback
from backend.nba_injuries import for_game as nba_injuries_for_game
from backend.providers import quote_status, timestamp
from backend.hosted import boot_store, start_hosted_worker, stop_hosted_worker
from backend.research_view import feed_payload, game as research_game
from backend.team_history import team_history
from backend.research_view import ops_health, performance_payload, slate as research_slate, slate_summary
from backend.operational_status import market_update_status, worker_health, research_window
from backend.odds_config import daily_credit_limit, monthly_credit_limit
from backend.store import utcnow
from backend import personalization as personal

API_PREFIXES = ('/api/', '/v1/', '/docs', '/redoc', '/openapi.json')
_SAVED_VIEW_LOG = logging.getLogger('uvicorn.error')
# These routes expose operational data or mutate shared state. Until settings
# are account-scoped, even reading them is restricted to the operator.
OPERATOR_PATHS = frozenset({'/api/ops', '/api/ops/coverage', '/api/learning/promote',
                            '/api/learning/rollback', '/api/bankroll'})


@asynccontextmanager
async def lifespan(_app):
    import traceback
    from .sample_data import sample_data_enabled
    try:
        if sample_data_enabled():
            boot_store()
        start_hosted_worker()
    except Exception:
        traceback.print_exc()
    yield
    stop_hosted_worker()


app = FastAPI(title='juju research', version='0.3.0', lifespan=lifespan)
PUBLIC_PATHS = {('/health', 'GET'), ('/ready', 'GET'), ('/health/worker', 'GET'), ('/api/auth/login', 'POST'), ('/api/auth/status', 'GET'),
                ('/api/cron/cycle', 'GET'), ('/api/auth/email/request', 'POST'),
                ('/api/auth/email/verify', 'POST'), ('/api/auth/email/link', 'POST'), ('/api/auth/logout', 'POST'),
                ('/api/auth/google/start', 'GET'), ('/api/auth/google/callback', 'GET'),
                ('/api/auth/password/login', 'POST'), ('/api/auth/password/request', 'POST'),
                ('/api/auth/password/callback', 'GET'), ('/api/auth/password/complete', 'POST')}


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class EmailBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class PasswordLoginBody(EmailBody):
    password: str = Field(min_length=1, max_length=128)


class PasswordCompleteBody(BaseModel):
    password: str = Field(min_length=12, max_length=128)
    inviteAccessToken: str | None = Field(default=None, min_length=10, max_length=8192)


class EmailCodeBody(EmailBody):
    code: str = Field(min_length=6, max_length=6)


class EmailLinkBody(BaseModel):
    accessToken: str = Field(min_length=10, max_length=8192)


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    league: Literal['nfl', 'nba', 'ncaab'] | None = None
    eventId: str | None = None
    remember: bool = False


class ContextBody(BaseModel):
    league: Literal['nfl', 'nba', 'ncaab'] | None = None
    eventId: str | None = None


class PushBody(BaseModel):
    subscription: dict
    watched: list[str] = Field(default_factory=list, max_length=100)
    topics: list[Literal['line_move','injury_flip','research','pick']] | None = Field(default=None, max_length=4)


class PushWatchBody(BaseModel):
    endpoint: str = Field(max_length=2048)
    watched: list[str] = Field(default_factory=list, max_length=100)
    topics: list[Literal['line_move','injury_flip','research','pick']] | None = Field(default=None, max_length=4)


class PushRemoveBody(BaseModel):
    endpoint: str = Field(max_length=2048)


class BankrollBody(BaseModel):
    bankroll: float | None = Field(default=None, gt=0)
    unitSize: float | None = Field(default=None, gt=0)
    kellyFraction: float | None = Field(default=None, gt=0, le=1)
    maxDailyUnits: float | None = Field(default=None, gt=0)
    maxLeagueUnits: float | None = Field(default=None, gt=0)
    maxBetUnits: float | None = Field(default=None, gt=0)


class PromoteBody(BaseModel):
    challengerVersion: str = Field(min_length=1, max_length=80)
    confirm: bool = False


class RollbackBody(BaseModel):
    confirm: bool = False


def web_dist():
    configured = os.getenv('JUJU_WEB_DIST', '').strip()
    if configured:
        return Path(configured)
    root = Path(__file__).resolve().parents[1]
    for candidate in (root / 'web' / 'dist', root / 'public'):
        if (candidate / 'index.html').is_file():
            return candidate
    return root / 'web' / 'dist'


def is_public_ui(path, method):
    if method not in {'GET', 'HEAD'}:
        return False
    if path in {'/', '/index.html', '/favicon.svg'}:
        return True
    if path.startswith('/assets/'):
        return True
    return not path.startswith(API_PREFIXES) and path not in {'/health', '/ready'}


@app.middleware('http')
async def protect_research(request: Request, call_next):
    path, method = request.url.path, request.method
    if path.startswith('/api/auth/password/') and method == 'POST':
        origin = request.headers.get('origin')
        if (origin and origin != email_auth.password_origin()) or request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'detail': 'Invalid sign-in request.'}, 403, headers={'Cache-Control': 'no-store'})
    if (path, method) in PUBLIC_PATHS or method == 'OPTIONS' or is_public_ui(path, method):
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        if path.startswith('/api/auth/') or is_public_ui(path, method):
            response.headers['Referrer-Policy'] = 'no-referrer'
        return response
    mode, subject = identify(request)
    if mode is None:
        if subject == 'unconfigured':
            return JSONResponse({'detail': 'Research access is not configured.'}, 503,
                                headers={'Cache-Control': 'no-store'})
        return JSONResponse({'detail': 'Authentication required.'}, 401,
                            headers={'WWW-Authenticate': 'Bearer', 'Cache-Control': 'no-store'})
    if path.rstrip('/') in OPERATOR_PATHS and not is_operator(mode, subject):
        return JSONResponse({'detail': 'Operator access required.'}, 403,
                            headers={'Cache-Control': 'no-store'})
    request.state.auth = {'mode': mode, 'subject': subject}
    started = perf_counter()
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    if method == 'GET' and path.startswith(('/api/', '/v1/')):
        elapsed_ms = (perf_counter() - started) * 1000
        response.headers['Server-Timing'] = f'app;dur={elapsed_ms:.1f}'
        if elapsed_ms >= 1000:
            route = getattr(request.scope.get('route'), 'path', 'unknown')
            _SAVED_VIEW_LOG.warning('Slow saved read: route=%s status=%s elapsed_ms=%.0f',
                                    route, response.status_code, elapsed_ms)
    return response


app.add_middleware(CORSMiddleware,
    allow_origins=os.getenv('RESEARCH_CORS_ORIGINS',
                            'http://localhost:8081,http://127.0.0.1:8081,http://localhost:5173,http://127.0.0.1:5173').split(','),
    allow_methods=['GET', 'HEAD', 'POST', 'OPTIONS'],
    allow_headers=['Authorization', 'Content-Type'],
    allow_credentials=True)


def store():
    try:
        return boot_store()
    except Exception as exc:
        raise RuntimeError('Research store is unavailable.') from exc


def _ensure_owner(db):
    username = os.getenv('JUJU_OWNER_USER', 'alex').strip() or 'alex'
    password = os.getenv('JUJU_OWNER_PASSWORD', '')
    if password and not db.user(username):
        db.upsert_user(username, hash_password(password), utcnow())
    return username


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith('/api/auth/'):
        return JSONResponse({'detail': 'Invalid sign-in request.'}, 422, headers={'Cache-Control':'no-store'})
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(RuntimeError)
async def runtime_error(_request: Request, exc: RuntimeError):
    if str(exc) == 'Research store is unavailable.':
        return JSONResponse({'detail': 'Research store is unavailable.'}, 503,
                            headers={'Cache-Control': 'no-store'})
    raise exc


@app.get('/health')
def health():
    return {'status': 'ok', 'recommendationsEnabled': False}


@app.get('/ready')
def ready():
    # Health is process liveness; readiness also verifies the configured durable
    # store. Never contact providers or initialize sample data here.
    from .store import open_store
    try:
        db = open_store(initialize=False) if os.getenv('JUJU_RUNTIME_ROLE') else open_store()
        db.check_ready()
    except Exception:
        return JSONResponse({'status': 'unavailable'}, 503, headers={'Cache-Control': 'no-store'})
    return {'status': 'ready'}


@app.get('/health/worker')
def worker_probe():
    # Separate from deployment readiness; a failed worker cannot roll back or
    # restart a healthy web service. Public output deliberately omits receipts.
    from .store import open_store
    from .operational_status import worker_health
    try:
        db = open_store(initialize=False)
        state = worker_health(db,utcnow())
        if state['healthy']:
            return JSONResponse({'status':'ok'},headers={'Cache-Control':'no-store'})
    except Exception:
        pass
    return JSONResponse({'status':'unavailable'},503,headers={'Cache-Control':'no-store'})


@app.get('/api/auth/status')
def auth_status(request: Request):
    from .cursor_identity import published_app
    hosted = published_app()
    mode, subject = identify(request)
    identity = getattr(request.state, 'cursor_identity', None) or {}
    password_login = bool(os.getenv('JUJU_OWNER_PASSWORD') and len(os.getenv('JUJU_AUTH_SECRET', '')) >= 32)
    return {'loginEnabled': password_login and not hosted and not email_auth.mode(),
            'emailLoginEnabled': bool(email_auth.mode() and email_auth.configuration()),
            'googleLoginEnabled': bool(email_auth.google_redirect()),
            'passwordLoginEnabled': bool(email_auth.password_redirect()),
            'passwordRecoveryPending': bool(email_auth.password_redirect() and email_auth.valid_pkce(
                request.cookies.get(email_auth.RECOVERY_CODE_COOKIE), request.cookies.get(email_auth.RECOVERY_VERIFIER_COOKIE))),
            'emailLoginRequired': email_auth.mode(),
            'loopbackDev': not local_auth_mode() and os.getenv('RESEARCH_ALLOW_LOOPBACK_DEV') == '1',
            'gatewayEnabled': gateway_enabled(),
            'hostedSignIn': hosted,
            'viewerName': subject if mode == 'user' else identity.get('name') if identity.get('verified') else None,
            'viewerSimulated': bool(identity.get('simulated'))}


@app.post('/api/auth/login')
def login(body: LoginBody):
    from .cursor_identity import published_app
    if published_app() or email_auth.mode():
        return JSONResponse({'detail': 'Authentication required.'}, 401, headers={'Cache-Control': 'no-store'})
    db = store()
    username = _ensure_owner(db)
    user = db.user(body.username)
    if body.username != username or not user or not verify_password(body.password, user['passwordHash']):
        return JSONResponse({'detail': 'Authentication required.'}, 401, headers={'Cache-Control': 'no-store'})
    token = issue_token(user['username'])
    response = JSONResponse({'username': user['username'], 'tokenType': 'Bearer'})
    from .cursor_identity import published_app
    secure_cookie = os.getenv('JUJU_COOKIE_SECURE') == '1' or published_app()
    response.set_cookie(COOKIE, token, httponly=True, samesite='lax', secure=secure_cookie)
    response.headers['Cache-Control'] = 'no-store'
    return response


def _email_auth_config():
    return email_auth.configuration() if email_auth.mode() else None


@app.post('/api/auth/email/request')
def email_request(body: EmailBody):
    config = _email_auth_config()
    if not config:
        return JSONResponse({'detail': 'Email sign-in is unavailable.'}, 503)
    # Never send to anyone except the pre-provisioned owner. Return the same
    # answer for non-owner addresses to avoid revealing which account exists.
    if body.email.strip().lower() != config[2]:
        return {'ok': True}
    if not email_auth.send_code(body.email, config):
        return JSONResponse({'detail': 'Could not send a code. Please wait and try again.'}, 429)
    return {'ok': True}


@app.post('/api/auth/email/verify')
def email_verify(body: EmailCodeBody):
    config = _email_auth_config()
    if not config:
        return JSONResponse({'detail': 'Email sign-in is unavailable.'}, 503)
    if not email_auth.verify_code(body.email, body.code, config):
        return JSONResponse({'detail': 'Invalid or expired sign-in code.'}, 401)
    return _email_session(config)


@app.post('/api/auth/email/link')
def email_link(body: EmailLinkBody):
    config = _email_auth_config()
    if not config:
        return JSONResponse({'detail': 'Email sign-in is unavailable.'}, 503)
    if not email_auth.verify_link(body.accessToken, config):
        return JSONResponse({'detail': 'Invalid or expired sign-in link.'}, 401)
    return _email_session(config)


@app.get('/api/auth/google/start')
def google_start():
    redirect = email_auth.google_redirect()
    config = _email_auth_config()
    if not redirect or not config:
        return RedirectResponse('/?signin=google_failed', status_code=303)
    location, verifier = email_auth.google_authorize(config, redirect)
    response = RedirectResponse(location, status_code=303, headers={'Referrer-Policy':'no-referrer'})
    response.set_cookie(email_auth.GOOGLE_COOKIE, verifier, httponly=True, secure=True,
                        samesite='lax', path='/', max_age=email_auth.GOOGLE_TTL)
    return response


@app.get('/api/auth/google/callback')
def google_callback(request: Request):
    config = _email_auth_config()
    verifier = request.cookies.get(email_auth.GOOGLE_COOKIE, '')
    code = request.query_params.get('code', '')
    accepted = bool(email_auth.google_redirect() and config and not request.query_params.get('error')
                    and email_auth.verify_google(code, verifier, config))
    response = RedirectResponse('/' if accepted else '/?signin=google_failed',
                                status_code=303, headers={'Referrer-Policy':'no-referrer'})
    response.delete_cookie(email_auth.GOOGLE_COOKIE, httponly=True, secure=True,
                           samesite='lax', path='/')
    if accepted:
        _set_owner_cookie(response, config)
    return response


def _password_config():
    return _email_auth_config() if email_auth.password_redirect() else None


def _set_recovery_cookie(response, name, value, ttl):
    response.set_cookie(name, value, httponly=True, secure=True, samesite='lax',
                        path='/', max_age=ttl)


def _clear_recovery_cookies(response):
    for name in (email_auth.RECOVERY_VERIFIER_COOKIE, email_auth.RECOVERY_CODE_COOKIE):
        response.delete_cookie(name, httponly=True, secure=True, samesite='lax', path='/')


@app.post('/api/auth/password/login')
def password_login(body: PasswordLoginBody):
    config = _password_config()
    if not config or body.email.strip().lower() != config[2]:
        return JSONResponse({'detail': 'Email or password is incorrect.'}, 401)
    # Serialize password login and reset for this pre-provisioned account.
    # A password verified immediately before a reset cannot issue a fresh
    # Juju session in the newly revoked generation.
    from .store import ResearchBusy
    try:
        db = email_auth.session_store()
        with db.exclusive('owner-password-auth'):
            if not email_auth.verify_password_login(body.email, body.password, config):
                return JSONResponse({'detail': 'Email or password is incorrect.'}, 401)
            response = _email_session(config, epoch=email_auth.session_epoch(config, db))
    except ResearchBusy:
        return JSONResponse({'detail': 'Try signing in again in a moment.'}, 429)
    except Exception:
        return JSONResponse({'detail': 'Sign-in is temporarily unavailable.'}, 503)
    _clear_recovery_cookies(response)
    return response


@app.post('/api/auth/password/request')
def password_request(body: EmailBody):
    config = _password_config()
    if not config:
        return JSONResponse({'detail': 'Password recovery is unavailable.'}, 503)
    verifier = email_auth.send_recovery(body.email, config, email_auth.password_redirect())
    response = JSONResponse({'ok': True})
    _clear_recovery_cookies(response)
    _set_recovery_cookie(response, email_auth.RECOVERY_VERIFIER_COOKIE, verifier,
                         email_auth.RECOVERY_VERIFIER_TTL)
    return response


@app.get('/api/auth/password/callback')
def password_callback(request: Request):
    # Do not exchange a one-use code on GET (mail link scanners and prefetchers
    # must not consume it). Strip the URL before rendering any application UI.
    code = request.query_params.get('code', '')
    verifier = request.cookies.get(email_auth.RECOVERY_VERIFIER_COOKIE, '')
    accepted = bool(_password_config() and not request.query_params.get('error')
                    and email_auth.valid_pkce(code, verifier))
    response = RedirectResponse('/?signin=password_reset' if accepted else '/?signin=password_failed',
                                status_code=303)
    if accepted:
        _set_recovery_cookie(response, email_auth.RECOVERY_CODE_COOKIE, code,
                             email_auth.RECOVERY_CODE_TTL)
    else:
        _clear_recovery_cookies(response)
    return response


@app.post('/api/auth/password/complete')
def password_complete(request: Request, body: PasswordCompleteBody):
    config = _password_config()
    if not config:
        return JSONResponse({'detail': 'Password setup is unavailable.'}, 503)
    from .store import ResearchBusy
    try:
        db = email_auth.session_store()
        with db.exclusive('owner-password-auth'):
            if body.inviteAccessToken:
                token = email_auth.invitation_access_token(body.inviteAccessToken, config)
            else:
                token = email_auth.recovery_access_token(
                    request.cookies.get(email_auth.RECOVERY_CODE_COOKIE, ''),
                    request.cookies.get(email_auth.RECOVERY_VERIFIER_COOKIE, ''), config)
            accepted = False
            if token:
                # Revoke before mutating the provider account. A failed
                # password change can require sign-in again, but a completed
                # change cannot leave old Juju cookies usable.
                email_auth.revoke_juju_sessions(config, db)
                accepted = email_auth.update_password(token, body.password, config)
    except ResearchBusy:
        return JSONResponse({'detail': 'Try again in a moment.'}, 429)
    except Exception:
        accepted = False
    if not accepted:
        response = JSONResponse({'detail': 'Could not set password. Request a new reset link and choose a strong password.'}, 400)
    else:
        response = JSONResponse({'ok': True})
        response.delete_cookie(COOKIE, httponly=True, secure=True, samesite='lax', path='/')
    _clear_recovery_cookies(response)
    return response


def _set_owner_cookie(response, config, *, epoch=None):
    if email_auth.password_redirect() and epoch is None:
        try:
            epoch = email_auth.session_epoch(config)
        except Exception as exc:
            raise RuntimeError('Research store is unavailable.') from exc
    token = issue_token(config[3], hours=12, method='supabase_otp', epoch=epoch)
    response.set_cookie(COOKIE, token, httponly=True, secure=True, samesite='lax', max_age=12*3600)


def _email_session(config, *, epoch=None):
    response = JSONResponse({'username': os.getenv('JUJU_OWNER_USER', 'alex').strip() or 'alex'})
    _set_owner_cookie(response, config, epoch=epoch)
    return response


@app.post('/api/auth/logout')
def logout():
    response = JSONResponse({'ok': True})
    response.delete_cookie(COOKIE, secure=email_auth.mode() or os.getenv('JUJU_COOKIE_SECURE') == '1',
                           httponly=True, samesite='lax')
    response.delete_cookie(email_auth.GOOGLE_COOKIE, httponly=True, secure=True, samesite='lax', path='/')
    _clear_recovery_cookies(response)
    return response


@app.get('/v1/providers')
def providers():
    db = store()
    return {'monthlyBudgetUsd': 100, 'billingEnforced': False, 'recommendationsEnabled': False, 'providers': [
        {'id': 'odds', 'name': 'The Odds API', 'configured': bool(os.getenv('ODDS_API_KEY')), 'leagues': ['nfl', 'ncaaf', 'nba', 'ncaab'], 'dailyLimit': daily_credit_limit(), 'monthlyLimit': monthly_credit_limit(), **db.usage('odds', utcnow())},
        {'id': 'cfbd', 'name': 'CollegeFootballData', 'configured': bool(os.getenv('CFBD_API_KEY')), 'leagues': ['ncaaf'], 'dailyLimit': int(os.getenv('CFBD_DAILY_REQUEST_LIMIT', '10')), 'monthlyLimit': int(os.getenv('CFBD_MONTHLY_REQUEST_LIMIT', '50')), **db.usage('cfbd', utcnow())},
        {'id': 'nflverse', 'name': 'nflverse schedules/results', 'configured': True, 'leagues': ['nfl'], 'dailyLimit': 1, 'monthlyLimit': 31, **db.usage('nflverse', utcnow())},
    ]}


@app.get('/v1/slate')
def slate(league: Literal['nfl', 'ncaaf', 'nba', 'ncaab'] = 'nfl', market: Literal['all', 'spreads', 'totals'] = 'all'):
    target = league if market == 'all' else f'{league}:{market}'
    db = store()
    snaps = db.recent('odds',target,limit=24 if market!='all' else 1)
    snapshot = snaps[0] if snaps else None
    if not snapshot:
        return {'league': league, 'status': 'unavailable', 'quotes': [], 'recommendationsEnabled': False, 'message': 'No provider snapshot has been collected. No sample quotes are substituted.'}
    now = utcnow()
    quotes = [{**q, 'status': quote_status(q, now)} for q in snapshot['data']['quotes'] if market == 'all' or q['market'] == ('Spread' if market == 'spreads' else 'Total')]
    findings=public_findings(db,snapshot,now) if market!='all' else []
    leads=holdouts(snaps,now) if market!='all' else []
    flags={r['eventId'] for r in leads}|{row['eventId'] for row in findings if row['moves']}
    context_previews=[]
    nba_context=db.latest('nba-official','injuries') if league=='nba' and flags else None
    examined=set()
    for q in quotes:
        event=q['eventId']
        if event not in flags or event in examined or q['status']!='current':
            continue
        examined.add(event)
        if len(examined)>12:
            break
        value=db.latest('verified-context',f'{league}:{event}')
        relevant={'availability','rest','venue'} | ({'weather'} if league=='nfl' and market=='totals' else set())
        notes=[]
        if value and value['data']['kickoff']==q['kickoff'] and value['data']['teams']==[q['away'],q['home']]:
            notes = [e for e in value['data']['entries'] if e['kind'] in relevant and timestamp(e['observedAt'])<=now<timestamp(e['validThrough'])]
        if nba_context:
            official=nba_injuries_for_game(nba_context['data'],q,now)
            if official:
                notes=[e for e in notes if e['kind']!='availability']+official
        notes.sort(key=lambda e:('availability','weather','rest','venue').index(e['kind']))
        if notes:
            note=notes[0]
            context_previews.append({'eventId':event,'kinds':sorted({e['kind'] for e in notes}),
                **{k:note[k] for k in ('title','detail','url','observedAt','validThrough')}})
    return {'league': league, 'status': 'available' if quotes else 'empty', 'marketScope': market, 'snapshotId': snapshot['snapshotId'], 'ingestedAt': snapshot['ingestedAt'], 'quotes': quotes, 'holdouts': leads, 'findings': findings, 'contextPreviews':context_previews, 'recommendationsEnabled': False, 'message': 'Provider research only. No validated model probabilities or recommendations.'}


@app.get('/v1/research')
def research(league: Literal['nfl', 'ncaaf'], year: int, week: int = 1):
    snapshot = store().latest('cfbd', f'{year}-{week}') if league == 'ncaaf' else store().latest('nflverse', str(year))
    return {'league': league, 'status': 'available' if snapshot else 'unavailable', 'snapshot': snapshot, 'historicalAvailabilityVerified': False, 'recommendationsEnabled': False}


@app.get('/v1/game-analysis')
def game_analysis(event: str, league: Literal['nfl', 'nba', 'ncaab'] = 'nfl',
                  market: Literal['spreads', 'totals'] = 'spreads'):
    db = store()
    snapshots = db.recent('odds', f'{league}:{market}')
    context = db.latest('verified-context', f'{league}:{event}')
    candidate = next((q for q in snapshots[0]['data']['quotes'] if q['eventId']==event),None) if snapshots else None
    entries = []
    if context and candidate and [candidate['away'],candidate['home']]==context['data']['teams'] and candidate['kickoff']==context['data']['kickoff']:
        entries = [row for row in context['data']['entries'] if row['market'] in (None,market)]
    now=utcnow()
    if candidate and league == 'nba':
        nba=db.latest('nba-official','injuries')
        official=nba_injuries_for_game(nba['data'] if nba else None,candidate,now)
        if official:
            entries=[e for e in entries if e['kind']!='availability']+official
    if candidate and league == 'nfl':
        for snap in snapshots:
            observed=timestamp(snap['ingestedAt'])
            if not observed or now-observed>timedelta(minutes=16):
                break
            found=next((row['injuries'] for row in (db.briefing(snap['snapshotId']) or []) if row['eventId']==event and
                        row['kickoff']==candidate['kickoff'] and row['injuries'] and row['injuries']['entries']),None)
            if found:
                at=timestamp(found['checkedAt']);ko=timestamp(candidate['kickoff'])
                if at and ko and at<=now<min(at+timedelta(minutes=15),ko):
                    entries=entries+[{'kind':'availability','title':'Official NFL injury report',
                        'detail':f"{row['player']} ({row['team']}) · {row['status']}.",
                        'url':'https://www.nfl.com/injuries/','observedAt':at.isoformat(),
                        'validThrough':min(at+timedelta(minutes=15),ko).isoformat()} for row in found['entries']]
                break
    result=analysis(snapshots,event,now,entries)
    return {'league': league, 'market':market, 'eventId':event, 'recommendationsEnabled':False, **result}


def read_saved_view(callback):
    # Hosted database is provisioned by startup; do not rerun DDL for a view.
    from .sample_data import sample_data_enabled
    from .store import open_store
    if sample_data_enabled():
        return callback(store())
    try:
        db = open_store(initialize=False) if os.getenv('JUJU_RUNTIME_ROLE') == 'web' and os.getenv('DATABASE_URL') else store()
        with db.read_scope():
            return callback(db)
    except Exception as exc:
        raise RuntimeError('Research store is unavailable.') from exc


def _research_reader_view(request, payload):
    """Remove owner-specific settings and control-plane data from research DTOs.

    Owner access is unchanged. This is a transitional restriction, not a
    substitute for a dedicated public response contract before public release.
    """
    auth = getattr(request.state, 'auth', {}) or {}
    if is_operator(auth.get('mode'), auth.get('subject')):
        return payload

    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value
        private = {'bankroll', 'sizing', 'settings', 'exposure', 'oddsQuota',
                   'oddsConfigured', 'budgetHealth', 'providerClaims', 'archiveHistory', 'archiveForm', 'forecastStatus', 'forecastHistory', 'scheduleContext', 'seasonComparison'}
        result = {key: clean(item) for key, item in value.items() if key not in private and key != 'ops'}
        if 'ops' in value and isinstance(value['ops'], dict):
            # Keep the public availability indication without operational
            # receipts, budget data, or provider error details.
            result['ops'] = {
                'healthy': value['ops'].get('healthy') is True,
                'alerts': [] if value['ops'].get('healthy') is True else
                          [{'kind': 'coverage', 'detail': 'Research coverage gaps remain.'}],
                'worker': {'status': 'not disclosed'},
            }
        return result
    return clean(payload)


@app.get('/api/slate')
def api_slate(request: Request, league: Literal['nfl', 'nba', 'ncaab'] | None = None, summary: bool = False):
    def read(db):
        if not summary:
            return research_slate(db, league)
        now = utcnow()
        data = slate_summary(db, league, now)
        auth = getattr(request.state, 'auth', {}) or {}
        if is_operator(auth.get('mode'), auth.get('subject')):
            for name, group in data['leagues'].items():
                if not group['games']:
                    continue
                form = archive_form.index(db, name, now)
                ratings = season_comparison.index(db, name, now)
                for card in group['games']:
                    if pair := season_comparison.compare(card, ratings, now):
                        card['seasonComparison'] = pair
                    archive_form.project(card, form, now)
        return data
    payload = read_saved_view(read)
    return _research_reader_view(request, payload)


@app.get('/api/games/{league}/{event_id}')
def api_game(league: Literal['nfl', 'nba', 'ncaab'], event_id: str, request: Request):
    def detail(db):
        row = research_game(db, league, event_id)
        if row:
            now = utcnow()
            health = worker_health(db, now)
            row = {**row, 'teamHistory': team_history(db, row, now),
                   'marketUpdates': market_update_status(health),
                   'researchWindowMinutes': research_window(health)}
            auth = getattr(request.state, 'auth', {}) or {}
            if is_operator(auth.get('mode'), auth.get('subject')):
                from .forecast_status import describe
                row['forecastStatus'] = describe(db, row, now, include_review=auth.get('mode') == 'user')
                if row.get('scheduleOnly'):
                    from .basketball_signals import schedule_context
                    try:
                        row['scheduleContext'] = schedule_context(db,row,now)
                    except (TypeError,ValueError,KeyError,AttributeError):
                        row['scheduleContext'] = None
                if not row.get('scheduleOnly'):
                    ratings = season_comparison.index(db, league, now)
                    if pair := season_comparison.compare(row, ratings, now):
                        row['seasonComparison'] = pair
                archive_form.project(row, archive_form.index(db, league, now), now, detail=True)
        return row
    row = read_saved_view(detail)
    if not row:
        return JSONResponse({'detail': 'No frozen research is saved for that game.', 'recommendationsEnabled': False}, 404)
    return _research_reader_view(request, row)


def _personal_owner(request):
    return personal.owner_key(getattr(request.state, 'auth', {}) or {},
                              getattr(request.state, 'cursor_identity', {}) or {})


@app.post('/api/ask')
def api_ask(body: AskBody, request: Request):
    db = store()
    owner = _personal_owner(request) if body.remember else None
    if not owner:
        return {**ask_juju(db, body.question, body.league, body.eventId), 'memoryEnabled': False}
    try:
        context = personal.context_key(body.league, body.eventId)
    except ValueError as exc:
        return JSONResponse({'detail': str(exc)}, 400)
    prior = personal.history(db, owner, context)
    reply = ask_juju(db, body.question, body.league, body.eventId, history=prior)
    turns = personal.append_turn(db, owner, context, body.question, reply)
    return {**reply, 'memoryEnabled': True, 'turns': turns}


@app.get('/api/ask/history')
def api_ask_history(request: Request, league: Literal['nfl', 'nba', 'ncaab'] | None = None, eventId: str | None = None):
    owner = _personal_owner(request)
    if not owner:
        return {'memoryEnabled': False, 'turns': []}
    try:
        context = personal.context_key(league, eventId)
    except ValueError as exc:
        return JSONResponse({'detail': str(exc)}, 400)
    return {'memoryEnabled': True, 'turns': personal.history(store(), owner, context)}


@app.post('/api/ask/clear')
def api_ask_clear(body: ContextBody, request: Request):
    owner = _personal_owner(request)
    if not owner:
        return {'memoryEnabled': False, 'turns': []}
    try:
        context = personal.context_key(body.league, body.eventId)
    except ValueError as exc:
        return JSONResponse({'detail': str(exc)}, 400)
    personal.clear_history(store(), owner, context)
    return {'memoryEnabled': True, 'turns': []}


@app.get('/api/push/config')
def api_push_config(request: Request):
    return personal.push_config() if _personal_owner(request) else {'enabled': False, 'publicKey': None}


@app.post('/api/push/subscribe')
def api_push_subscribe(body: PushBody, request: Request):
    owner = _personal_owner(request)
    if not owner:
        return JSONResponse({'detail': 'Personal sign-in required.'}, 403)
    if not personal.push_config()['enabled']:
        return JSONResponse({'detail': 'Push is not configured on the server.'}, 503)
    try:
        personal.save_subscription(store(), owner, body.subscription, body.watched, body.topics)
    except ValueError as exc:
        return JSONResponse({'detail': str(exc)}, 400)
    return {'ok': True}


@app.post('/api/push/watches')
def api_push_watches(body: PushWatchBody, request: Request):
    owner = _personal_owner(request)
    if not owner:
        return JSONResponse({'detail': 'Personal sign-in required.'}, 403)
    try:
        updated = personal.update_watches(store(), owner, body.endpoint, body.watched, body.topics)
    except ValueError as exc:
        return JSONResponse({'detail': str(exc)}, 400)
    return {'ok': updated}


@app.post('/api/push/unsubscribe')
def api_push_unsubscribe(body: PushRemoveBody, request: Request):
    owner = _personal_owner(request)
    if not owner:
        return JSONResponse({'detail': 'Personal sign-in required.'}, 403)
    personal.remove_subscription(store(), owner, body.endpoint)
    return {'ok': True}


@app.get('/api/performance')
def api_performance(request: Request):
    auth = getattr(request.state, 'auth', {}) or {}
    if auth.get('mode') == 'user' and is_operator('user', auth.get('subject')):
        return read_saved_view(lambda db: performance_payload(db, include_owner_history=True))
    return _research_reader_view(request, read_saved_view(performance_payload))


@app.get('/api/ops')
def api_ops():
    return read_saved_view(ops_health)


@app.get('/api/ops/coverage')
def api_coverage(history: bool = False):
    from .coverage_board import render
    return HTMLResponse(read_saved_view(lambda db: render(db, utcnow(), history=history)),
                        headers={'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"})


@app.get('/api/feed')
def api_feed(request: Request):
    return _research_reader_view(request, read_saved_view(feed_payload))


@app.get('/api/learning')
def api_learning(request: Request):
    return _research_reader_view(request, read_saved_view(lambda db: learning_payload(db, utcnow())))


@app.post('/api/learning/promote')
def api_promote(body: PromoteBody):
    result = promote(store(), body.challengerVersion, utcnow(), confirm=body.confirm)
    status = 200 if result.get('ok') else 409
    return JSONResponse(result, status)


@app.post('/api/learning/rollback')
def api_rollback(body: RollbackBody):
    result = rollback(store(), utcnow(), confirm=body.confirm)
    status = 200 if result.get('ok') else 409
    return JSONResponse(result, status)


@app.get('/api/bankroll')
def api_bankroll():
    return read_saved_view(lambda db: {'settings': load_settings(db), 'recommendationsEnabled': False})


@app.post('/api/bankroll')
def api_bankroll_save(body: BankrollBody):
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    return {'settings': save_settings(store(), payload, utcnow()), 'recommendationsEnabled': False}


def _cron_authorized(request: Request):
    import hashlib
    import hmac
    secret = os.getenv('CRON_SECRET', '').strip()
    if len(secret) < 16:
        return False
    presented = request.headers.get('authorization', '')
    bearer = presented.split(' ', 1)[1] if presented.lower().startswith('bearer ') else ''
    header = request.headers.get('x-cron-secret', '')
    candidate = bearer or header
    if not candidate:
        return False
    return hmac.compare_digest(
        hashlib.sha256(candidate.encode()).digest(),
        hashlib.sha256(secret.encode()).digest(),
    )


@app.get('/api/cron/cycle')
def api_cron_cycle(request: Request):
    if not _cron_authorized(request):
        return JSONResponse({'detail': 'Authentication required.'}, 401, headers={'Cache-Control': 'no-store'})
    # Cron endpoint retained for compatibility, never starts collection.
    receipt = {'status': 'held', 'reason': 'standalone_worker_owns_collection'}
    return {'ok': receipt.get('status') == 'ok', 'receipt': receipt, 'recommendationsEnabled': False}


@app.post('/api/refresh')
def api_refresh(request: Request, stage: str | None = None):
    db = boot_store()
    stage = stage or request.query_params.get('stage') or 'all'
    if stage not in {'all', 'odds', 'research'}:
        return JSONResponse({'detail': 'Unknown refresh stage.'}, 400)
    slate = research_slate(db)
    return {'ok': False, 'reason': 'standalone_worker_owns_collection', 'stage': stage,
            'slate': slate, 'oddsQuota': slate.get('oddsQuota'), 'webResearch': slate.get('webResearch'),
            'recommendationsEnabled': False}


@app.get('/api/session')
def api_session(request: Request):
    from .cursor_identity import published_app
    auth = getattr(request.state, 'auth', {}) or {}
    identity = getattr(request.state, 'cursor_identity', {}) or {}
    return {
        'mode': auth.get('mode'),
        'name': identity.get('name') or auth.get('subject'),
        'hostedSignIn': published_app(),
        'simulated': bool(identity.get('simulated')),
        'recommendationsEnabled': False,
    }


ASSET_TYPES = {
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.json': 'application/json',
    '.map': 'application/json',
    '.ico': 'image/x-icon',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
}


FALLBACK_HTML = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    '<title>juju</title></head><body><p>juju</p></body></html>'
)


def html_index():
    try:
        index = web_dist() / 'index.html'
        if index.is_file():
            return HTMLResponse(index.read_text(encoding='utf-8'), media_type='text/html; charset=utf-8')
    except OSError:
        pass
    return HTMLResponse(FALLBACK_HTML, media_type='text/html; charset=utf-8')


def typed_file(path: Path):
    media_type = ASSET_TYPES.get(path.suffix.lower(), 'application/octet-stream')
    return Response(path.read_bytes(), media_type=media_type)


@app.api_route('/', methods=['GET', 'HEAD'])
def spa_index():
    return html_index()


@app.api_route('/index.html', methods=['GET', 'HEAD'])
def spa_index_html():
    return html_index()


@app.api_route('/favicon.svg', methods=['GET', 'HEAD'])
def favicon():
    path = web_dist() / 'favicon.svg'
    if path.is_file():
        return typed_file(path)
    return JSONResponse({'detail': 'Not Found'}, 404)


@app.api_route('/sw.js', methods=['GET', 'HEAD'])
@app.api_route('/manifest.webmanifest', methods=['GET', 'HEAD'])
def pwa_file(request: Request):
    path = web_dist() / request.url.path.lstrip('/')
    if not path.is_file():
        return JSONResponse({'detail': 'Not Found'}, 404)
    media = 'application/manifest+json' if path.suffix == '.webmanifest' else 'application/javascript; charset=utf-8'
    return Response(path.read_bytes(), media_type=media, headers={'Service-Worker-Allowed': '/'})


@app.api_route('/assets/{asset_path:path}', methods=['GET', 'HEAD'])
def spa_asset(asset_path: str):
    path = (web_dist() / 'assets' / asset_path).resolve()
    root = (web_dist() / 'assets').resolve()
    if path.is_file() and path.is_relative_to(root):
        return typed_file(path)
    return JSONResponse({'detail': 'Not Found'}, 404)


@app.api_route('/{full_path:path}', methods=['GET', 'HEAD'])
def spa(full_path: str):
    if full_path.startswith(('api/', 'v1/', 'assets/')) or full_path in {'health', 'ready', 'docs', 'redoc', 'openapi.json'}:
        return JSONResponse({'detail': 'Not Found'}, 404)
    return html_index()

