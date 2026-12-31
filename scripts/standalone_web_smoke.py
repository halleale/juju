"""CI-only mobile Chromium test. Uses disposable synthetic data, never real keys."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs, urlsplit
import urllib.request

from playwright.sync_api import expect, sync_playwright
from backend.store import Store

ROOT = Path(__file__).resolve().parents[1]

def main():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'fixture.sqlite'
        store = Store(path)
        now = datetime.now(timezone.utc)
        for league in ('nfl', 'nba', 'ncaab'):
            store.save('provider-events', league, {
                'providerCoverageOnly': True, 'source': 'The Odds API events',
                'events': [{'eventId': 'fixture-'+league, 'home': 'Fixture Home',
                            'away': 'Fixture Away', 'kickoff': (now+timedelta(days=2)).isoformat()}],
            }, now)
        env = {
            'PATH': os.environ['PATH'], 'HOME': os.environ.get('HOME', tmp),
            'PYTHONPATH': str(ROOT), 'RESEARCH_DB_PATH': str(path),
            'JUJU_AUTH_MODE': 'local', 'JUJU_OWNER_USER': 'fixture',
            'JUJU_OWNER_PASSWORD': 'test-only-password', 'JUJU_AUTH_SECRET': 't'*32,
            'JUJU_COOKIE_SECURE':'0', 'JUJU_SAMPLE_DATA':'1',
            'JUJU_LIVE_COLLECTION':'0', 'JUJU_LIVE_AI_RESEARCH':'0',
            'JUJU_HOSTED_WORKER':'0', 'JUJU_WEB_DIST': str(ROOT/'web'/'dist'),
        }
        origin = 'http://127.0.0.1:8765'
        proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'backend.api:app',
                                 '--host', '127.0.0.1', '--port', '8765'], cwd=ROOT, env=env)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(origin+'/health',timeout=1) as result:
                        if result.status == 200:
                            break
                except OSError:
                    time.sleep(.5)
            else:
                raise AssertionError('Local smoke API unavailable')
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv('JUJU_BROWSER_EXECUTABLE') or None)
                context = browser.new_context(**playwright.devices['iPhone 13'],service_workers='block')
                page = context.new_page()
                external, mutating, errors = [], [], []
                def guard(route):
                    req=route.request
                    if not req.url.startswith(origin+'/'):
                        external.append(req.url)
                        route.abort()
                    elif req.method not in ('GET','HEAD') and not (
                        req.method=='POST' and req.url==origin+'/api/auth/login'):
                        mutating.append(req.method+' '+req.url)
                        route.abort()
                    else:
                        route.continue_()
                page.route('**/*',guard)
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(origin+'/games')
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Sign-in layout overflow'
                page.get_by_label('Username').fill('fixture')
                page.get_by_label('Password').fill('test-only-password')
                page.get_by_role('button',name='Sign in').click()
                page.get_by_text('Sample data',exact=False).wait_for()
                page.get_by_role('button',name='NBA',exact=True).click()
                page.get_by_role('button', name='All upcoming', exact=True).click()
                page.get_by_text('Sample Lakes',exact=True).wait_for()
                page.locator('a.game-card-link').first.click()
                page.get_by_role('tab',name='Market',exact=True).click()
                page.get_by_role('heading',name='Saved line movement').wait_for()
                page.get_by_role('tab',name='Evidence',exact=True).click()
                page.get_by_role('heading',name='Research coverage').wait_for()
                page.locator('.bottom-nav').get_by_role('link',name='Games',exact=True).click()
                date = (now + timedelta(days=2)).astimezone(ZoneInfo('America/New_York')).date().isoformat()
                nba = page.get_by_role('button', name='NBA', exact=True)
                page.get_by_role('button', name='Find a team').click()
                search = page.get_by_role('searchbox', name='Find a team')
                card = page.locator('a.game-card-link')

                def check_slate():
                    expect(nba).to_have_attribute('aria-pressed', 'true')
                    expect(search).to_have_value('Fixture')
                    expect(card).to_have_count(1)
                    expect(card).to_have_attribute('href', '/games/nba/fixture-nba')
                    assert parse_qs(urlsplit(page.url).query) == {
                        'league': ['nba'], 'date': [date], 'q': ['Fixture']}, page.url

                for attempt in range(20):
                    page.get_by_role('button', name='All sports', exact=True).click()
                    page.get_by_role('button', name='All upcoming', exact=True).click()
                    search.fill('')
                    # No wait for a render between inputs. Previously the date erased the league.
                    nba.click()
                    page.locator(f'button[data-date="{date}"]').click()
                    search.fill('Fixture')
                    check_slate()
                    if attempt % 2:
                        page.reload()
                        check_slate()
                    card.evaluate("a => a.scrollIntoView({block:'center'})")
                    position = page.evaluate('window.scrollY')
                    card.click()
                    page.get_by_text('No verified matchup briefing or current quote is shown yet.', exact=False).wait_for()
                    if attempt % 2:
                        page.go_back()
                    else:
                        page.get_by_role('link', name='← Games', exact=True).click()
                    check_slate()
                    expect(card).to_be_focused()
                    assert abs(page.evaluate('window.scrollY') - position) <= 2, (attempt, position, page.evaluate('window.scrollY'))
                page.get_by_role('button',name='Refresh',exact=False).click()
                page.get_by_role('button',name='Refresh',exact=False).wait_for()
                page.locator('.bottom-nav').get_by_role('link',name='Results',exact=True).click()
                page.get_by_role('heading',name='Track record').wait_for()
                assert not external and not mutating and not errors,(external,mutating,errors)
                browser.close()
            with Store(path).connect() as db:
                for table in ('usage','provider_claims','ai_research_claims'):
                    assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0,table
            print('Mobile smoke: login, games, date, matchup tabs, read-only refresh, results; zero provider claims')
        finally:
            proc.terminate()
            proc.wait(timeout=10)

if __name__=='__main__':
    main()

