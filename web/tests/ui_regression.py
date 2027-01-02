"""Deterministic browser regression suite. Every API response is a local fixture.

Run against the built web client, not a deployed service. No real credentials,
notifications, provider requests, or user-specific data are used.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageChops
from playwright.sync_api import expect, sync_playwright

ORIGIN = "http://127.0.0.1:5173"
NOW = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
AT = NOW.isoformat()
KICKOFF = (NOW + timedelta(hours=3)).isoformat()
OUT = Path(os.getenv("JUJU_REGRESSION_ARTIFACTS", "/tmp/juju-regression"))
BASELINES = Path(__file__).parent / "visual_baselines"
OUT.mkdir(parents=True, exist_ok=True)
RECORD = os.getenv("JUJU_RECORD_VISUAL_BASELINES") == "1"
VISUAL_FAILURES = []
METRICS = {}
LEAGUES = {"nfl": "NFL", "nba": "NBA", "ncaab": "Men's college basketball"}


def game(league, index, *, pending=False, kickoff=KICKOFF):
    event = f"{league}-{index}"
    away = f"{league.upper()} Fixture Away {index:02d}"
    home = f"{league.upper()} Fixture Home {index:02d}"
    offers = [{"bookKey": "fanduel", "selection": name, "line": line, "odds": -110, "capturedAt": AT}
              for name, line in [(home, -3.5), (away, 3.5)]]
    result = {
        "decisionKey": event, "eventId": event, "league": league, "home": home, "away": away,
        "kickoff": kickoff, "savedAt": AT, "researchStatus": "sourced", "verdictLabel": "Saved research",
        "featuredOffer": offers[0], "offers": offers, "recommendationsEnabled": False,
        "reasoning": {"thesis": f"Saved market observation for {event}.", "countercase": "Availability unresolved.",
                      "mode": "deterministic", "invalidators": [],
                      "citations": [{"claim": f"Fixture citation for {event}", "sourceUrl": "https://example.invalid/source", "observedAt": AT}]},
        "evidence": [{"kind": "availability", "detail": "Synthetic availability note"}],
        "currentMarket": {"state": "observed", "bookCount": 1,
                          "consensus": {"firstSavedLine": -2, "currentLine": -3.5, "lineMove": -1.5},
                          "books": {"fanduel": {"firstSaved": {"line": -2, "odds": -110, "observedAt": (NOW-timedelta(hours=2)).isoformat()},
                                                "latestSaved": {"line": -3.5, "odds": -110, "observedAt": AT}}}},
    }
    if pending:
        result.update(scheduleOnly=True, scheduleSource="Fixture listing", offers=[], featuredOffer=None,
                      researchStatus="not_evaluated", reasoning=None, currentMarket=None, evidence=[])
    return result


def slate(large=False):
    groups = {}
    for league, title in LEAGUES.items():
        games = [game(league, i) for i in range(21 if large else 1)]
        games.append(game(league, 99, pending=True))
        groups[league] = {
            "league": league, "title": title, "games": games,
            "coverage": {"marketSnapshotStatus": "saved", "marketSnapshotAt": AT,
                         "upcomingBriefs": len(games)-1, "withVerifiedContext": len(games)-1, "marketOnly": 0},
            "scheduleCoverage": {"state": "fresh", "observedAt": AT, "officialComplete": False,
                                 "listedUpcoming": len(games), "basis": "fixture"},
            "marketSnapshotStatus": "saved", "marketSnapshotAt": AT,
        }
    return {"generatedAt": AT, "recommendationsEnabled": False, "demoFixtures": False,
            "message": "Fixture only", "leagues": groups}


class Fixture:
    def __init__(self, context, *, large=False, private=False):
        self.data = slate(large)
        self.private = private
        self.signed_in = not private
        self.password_enabled = False
        self.recovery_pending = False
        self.hits = Counter()
        self.failures = {}
        self.held = {}
        self.history = defaultdict(list)
        self.errors = []
        self.unexpected = []
        self.events = []
        context.route("**/*", self.route)
        context.on("page", lambda p: p.on("pageerror", lambda err: self.errors.append(str(err))))

    def route(self, route):
        req = route.request
        url = urlsplit(req.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            # Deliberately block the external logo catalog. No data leaves the fixture.
            route.abort()
            return
        if not url.path.startswith("/api/"):
            route.continue_()
            return
        path = url.path.removeprefix("/api/")
        self.hits[path] += 1
        query = parse_qs(url.query)
        method = req.method
        if method != "GET" and path not in {"ask", "ask/clear", "auth/email/request", "auth/email/link", "auth/logout", "auth/password/login", "auth/password/request", "auth/password/complete"}:
            self.unexpected.append(f"{method} {path}")
            route.fulfill(status=405, body="Unexpected mutation")
            return
        mode = self.failures.get(path)
        if mode == "hold":
            self.held[path] = route
            return
        if mode == "offline":
            route.abort("internetdisconnected")
            return
        if mode == "html":
            route.fulfill(status=200, content_type="text/html", body="<html>Not JSON</html>")
            return
        if isinstance(mode, int):
            self.reply(route, {"detail": "Session expired" if mode in (401, 403) else "Fixture service unavailable"}, mode)
            return
        if path == "auth/status":
            self.reply(route, {"loginEnabled": self.private, "loopbackDev": not self.private,
                               "emailLoginEnabled": self.private, "emailLoginRequired": self.private,
                               "googleLoginEnabled": self.private,
                               "passwordLoginEnabled": self.password_enabled, "passwordRecoveryPending": self.recovery_pending,
                               "viewerName": "Fixture owner" if self.private and self.signed_in else ""})
            return
        if path == "auth/google/start":
            # A local page simulates the provider returning after cancellation.
            route.fulfill(status=200, content_type="text/html",
                          body="<script>window.location.replace('/?signin=google_failed')</script>")
            return
        if path == "auth/email/request":
            assert req.post_data_json["email"] == "fixture@example.invalid"
            self.reply(route, {"ok": True})
            return
        if path == "auth/email/link":
            assert req.post_data_json["accessToken"] == "fixture-magic-token"
            self.signed_in = True
            self.reply(route, {"username": "Fixture owner"})
            return
        if path == "auth/password/login":
            assert req.post_data_json["email"] == "fixture@example.invalid"
            if req.post_data_json["password"] != "fixture-long-password":
                self.reply(route, {"detail": "Email or password is incorrect."}, 401)
                return
            self.signed_in = True
            self.reply(route, {"username": "Fixture owner"})
            return
        if path == "auth/password/request":
            assert req.post_data_json == {"email": "fixture@example.invalid"}
            self.reply(route, {"ok": True})
            return
        if path == "auth/password/complete":
            assert req.post_data_json["password"] == "fixture-long-password"
            assert self.recovery_pending or req.post_data_json.get("inviteAccessToken") == "fixture-invite-token"
            self.recovery_pending = False
            self.signed_in = False
            self.reply(route, {"ok": True})
            return
        if path == "auth/logout":
            self.signed_in = False
            self.recovery_pending = False
            self.reply(route, {"ok": True})
            return
        if self.private and not self.signed_in and path != "push/config":
            self.reply(route, {"detail": "Session expired"}, 401)
            return
        if path == "slate":
            # Home and Ask must not call the heavyweight slate endpoint.
            if query.get("summary") != ["1"]:
                self.unexpected.append("Non-summary slate request")
            self.reply(route, self.data)
            return
        if path.startswith("games/"):
            _, league, event = path.split("/")
            found = next((row for row in self.data["leagues"][league]["games"] if row["eventId"] == event), None)
            self.reply(route, found or {"detail": "Game not found"}, 200 if found else 404)
            return
        if path == "push/config":
            self.reply(route, {"enabled": False, "publicKey": None})
            return
        if path == "feed":
            self.reply(route, {"generatedAt": AT, "events": self.events})
            return
        if path in {"ask", "ask/history", "ask/clear"}:
            body = req.post_data_json if method == "POST" else {}
            league = body.get("league") or query.get("league", ["all"])[0]
            event = body.get("eventId") or query.get("eventId", [""])[0]
            key = (league, event)
            if path == "ask/clear":
                self.history[key].clear()
            if path == "ask":
                answer = f"Fixture answer for {event or 'all'}: " + ("Long saved research evidence. " * 65)
                reply = {"answer": answer, "citations": [], "recommendationsEnabled": False, "demoFixtures": False}
                self.history[key].append({"question": body["question"], "reply": reply})
                self.reply(route, {**reply, "memoryEnabled": True, "turns": self.history[key]})
            else:
                self.reply(route, {"memoryEnabled": True, "turns": self.history[key]})
            return
        self.unexpected.append(path)
        self.reply(route, {"detail": "Unexpected fixture endpoint"}, 404)

    @staticmethod
    def reply(route, data, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

    def check(self):
        assert not self.errors, self.errors
        assert not self.unexpected, self.unexpected


def make_page(browser, *, width=390, height=844, mobile=False, large=False, private=False, clock=False):
    context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1,
                                  timezone_id="America/New_York", locale="en-US", reduced_motion="reduce",
                                  service_workers="block", is_mobile=mobile, has_touch=mobile)
    fixture = Fixture(context, large=large, private=private)
    page = context.new_page()
    page.set_default_timeout(6000)
    if clock:
        page.clock.install(time=NOW)
    else:
        page.clock.set_fixed_time(NOW)
    return context, page, fixture


def no_overflow(page):
    dimensions = page.evaluate("""() => ({
        scroll: document.documentElement.scrollWidth, viewport: window.innerWidth,
        offenders: [...document.querySelectorAll('body *')].filter(el => {
            const r=el.getBoundingClientRect();
            return r.right > window.innerWidth + 1 || r.left < -1;
        }).slice(0,12).map(el => ({tag:el.tagName,className:String(el.className),
            left:el.getBoundingClientRect().left,right:el.getBoundingClientRect().right}))
    })""")
    assert dimensions["scroll"] <= dimensions["viewport"], f"Horizontal overflow: {dimensions}"


def snapshot(page, name, reset_scroll=True):
    # Use fixed fixture time, viewport, timezone, font loading and a pinned CI browser.
    if reset_scroll:
        page.evaluate("window.scrollTo(0,0)")
    page.evaluate("document.fonts.ready")
    page.mouse.move(1, 1)
    actual = OUT / f"{name}.png"
    page.screenshot(path=str(actual), animations="disabled", caret="hide", scale="css")
    baseline = BASELINES / actual.name
    if RECORD:
        BASELINES.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(actual.read_bytes())
        return
    if not baseline.exists():
        VISUAL_FAILURES.append(f"{name}: baseline missing (review CI artifact before recording)")
        return
    with Image.open(baseline) as expected_image, Image.open(actual) as actual_image:
        expected_image, actual_image = expected_image.convert("RGB"), actual_image.convert("RGB")
        if expected_image.size != actual_image.size:
            VISUAL_FAILURES.append(f"{name}: viewport dimensions changed")
            return
        diff = ImageChops.difference(expected_image, actual_image)
        changed = sum(max(pixel) > 24 for pixel in diff.getdata())
        ratio = changed / (diff.width * diff.height)
        if ratio > 0.005:
            diff.save(OUT / f"{name}-diff.png")
            VISUAL_FAILURES.append(f"{name}: {ratio:.2%} pixels changed (limit 0.5%)")


def visual(browser):
    for width, height in [(390, 844), (1280, 900)]:
        ctx, page, f = make_page(browser, width=width, height=height)
        try:
            f.data["leagues"]["nfl"]["games"][0]["matchupDepth"] = {"factors": [{"id":"nfl_matchup_efficiency","status":"verified","detail":"Synthetic source metrics","sourceUrl":"https://example.invalid/stats","observedAt":AT,"values":{"away":{"passOff":0.1,"passAllowed":-0.1,"games":8},"home":{"passOff":-0.2,"passAllowed":0.2,"games":9}}}]}
            page.goto(ORIGIN + "/games")
            expect(page.get_by_role("group", name="Game date (ET)")).to_be_visible()
            expect(page.locator(".game-card")).to_have_count(6)
            expect(page.get_by_text("Local research session", exact=True)).to_be_visible()
            snapshot(page, f"games-{width}")
            page.locator(".game-card-link").first.click()
            expect(page.get_by_role("heading", name="Saved market observation for nfl-0.")).to_be_visible()
            snapshot(page, f"matchup-{width}")
            page.locator(".matchup-comparison").scroll_into_view_if_needed()
            snapshot(page, f"comparison-{width}", reset_scroll=False)
            no_overflow(page)
            page.goto(ORIGIN)
            expect(page.get_by_role("heading", name="Today", exact=True)).to_be_visible()
            expect(page.locator(".discover-result")).to_have_count(3)
            snapshot(page, f"discover-{width}")
            no_overflow(page)
            f.check()
        finally:
            ctx.close()


def elapsed(label, start, limit):
    ms = (perf_counter() - start) * 1000
    METRICS[label] = round(ms, 1)
    assert ms <= limit, f"{label}: {ms:.0f} ms exceeded CI guardrail {limit} ms"


def large_slate(browser, engine):
    ctx, page, f = make_page(browser, large=True, mobile=True)
    try:
        start = perf_counter()
        page.goto(ORIGIN + "/games")
        expect(page.locator(".game-card")).to_have_count(66)
        elapsed(f"{engine}/cold-slate-ms", start, 5000)
        assert f.hits["slate"] == 1 and not any(k.startswith("games/") for k in f.hits), f.hits
        start = perf_counter()
        page.get_by_role("button", name="NBA", exact=True).click()
        expect(page.locator(".game-card")).to_have_count(22)
        elapsed(f"{engine}/sport-filter-ms", start, 2000)
        # Measure a real touch separately from Playwright's locator and action waits.
        page.get_by_role("button", name="All sports", exact=True).tap()
        expect(page.locator(".game-card")).to_have_count(66)
        page.evaluate("""() => {
          window.filterPaint = new Promise(resolve => {
            document.addEventListener('touchend', () => {
              const start = performance.now();
              const observer = new MutationObserver(() => {
                if (document.querySelectorAll('.game-card').length !== 22) return;
                observer.disconnect();
                requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now()-start)));
              });
              observer.observe(document.body, {childList:true, subtree:true});
            }, {once:true, capture:true, passive:true});
          });
        }""")
        page.get_by_role("button", name="NBA", exact=True).tap()
        expect(page.locator(".game-card")).to_have_count(22)
        touch_ms = page.evaluate("() => Promise.race([window.filterPaint, new Promise(r=>setTimeout(()=>r(null),3000))])")
        assert touch_ms is not None, "The touch did not update the slate"
        METRICS[f"{engine}/touch-to-frame-ms"] = round(touch_ms, 1)
        no_overflow(page)
        assert f.hits["slate"] == 1, f.hits
        page.get_by_role("button", name="Find a team").click()
        page.get_by_role("searchbox", name="Find a team").fill("NBA Fixture Away 07")
        expect(page.locator(".game-card")).to_have_count(1)
        start = perf_counter()
        page.locator(".game-card-link").click()
        expect(page.get_by_role("heading", name="Saved market observation for nba-7.")).to_be_visible()
        elapsed(f"{engine}/matchup-ms", start, 2500)
        assert f.hits["games/nba/nba-7"] == 1
        page.get_by_role("tab", name="Evidence").click()
        expect(page.get_by_text("Fixture citation for nba-7", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="example.invalid")).to_have_attribute("href", "https://example.invalid/source")
        f.failures["slate"] = "hold"
        start = perf_counter()
        with page.expect_request(lambda req: urlsplit(req.url).path == "/api/slate"):
            page.get_by_role("link", name="← Games", exact=True).click()
        expect(page.get_by_role("searchbox", name="Find a team")).to_have_value("NBA Fixture Away 07")
        expect(page.get_by_text("NBA Fixture Away 07", exact=True)).to_be_visible()
        elapsed(f"{engine}/cached-return-ms", start, 1500)
        # The cached card must display even before the held background refresh returns.
        expect(page.get_by_role("button", name="Refreshing…")).to_be_visible()
        assert f.held.get("slate") is not None
        del f.failures["slate"]
        f.reply(f.held.pop("slate"), f.data)
        expect(page.get_by_role("button", name="Refresh")).to_be_enabled()
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def failures(browser, engine):
    ctx, page, f = make_page(browser, mobile=True, clock=True)
    try:
        f.failures["slate"] = "hold"
        with page.expect_request(lambda req: urlsplit(req.url).path == "/api/slate"):
            page.goto(ORIGIN + "/games")
        expect(page.get_by_role("status", name="Loading research")).to_be_visible()
        # Advance the browser's clock, not the CI wall clock, across the 25-second timeout.
        page.clock.fast_forward(26_000)
        expect(page.get_by_role("alert")).to_contain_text("Loading is taking too long")
        del f.failures["slate"]
        page.get_by_role("button", name="Retry").click()
        expect(page.locator(".game-card")).to_have_count(6)
        for mode, message in [(503, "Fixture service unavailable"), ("html", "instead of data"), ("offline", "Showing previously loaded games")]:
            f.failures["slate"] = mode
            page.get_by_role("button", name="Refresh").click()
            expect(page.get_by_role("alert")).to_contain_text(message)
            expect(page.locator(".game-card")).to_have_count(6)
            del f.failures["slate"]
            page.get_by_role("button", name="Retry").click()
            expect(page.get_by_role("alert")).to_have_count(0)
            expect(page.get_by_role("button", name="Refresh")).to_be_enabled()
        # An authorization failure must not leave the previous slate visible.
        f.failures["slate"] = 401
        page.get_by_role("button", name="Refresh").click()
        expect(page.get_by_role("alert")).to_contain_text("Session expired")
        expect(page.locator(".game-card")).to_have_count(0)
        del f.failures["slate"]
        page.get_by_role("button", name="Retry").click()
        expect(page.locator(".game-card")).to_have_count(6)
        f.failures["games/nfl/nfl-0"] = 503
        page.locator(".game-card-link").first.click()
        expect(page.get_by_role("alert")).to_contain_text("Fixture service unavailable")
        del f.failures["games/nfl/nfl-0"]
        page.get_by_role("button", name="Retry").click()
        expect(page.get_by_role("heading", name="Saved market observation for nfl-0.")).to_be_visible()
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def coverage_and_watch(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True)
    try:
        f.data["marketUpdates"] = "paused"
        f.data["leagues"]["nfl"]["coverage"].update(marketSnapshotStatus="stale", marketSnapshotAt=(NOW-timedelta(hours=8)).isoformat())
        tomorrow = (NOW+timedelta(days=1)).isoformat()
        f.data["leagues"]["nba"]["games"] = [game("nba", 55, pending=True, kickoff=tomorrow)]
        f.data["leagues"]["nba"]["scheduleCoverage"].update(officialComplete=True, listedUpcoming=1)
        f.data["leagues"]["ncaab"]["games"] = []
        f.data["leagues"]["ncaab"]["scheduleCoverage"].update(state="unavailable", officialComplete=False)
        page.goto(ORIGIN + "/games")
        expect(page.locator(".market-warning")).to_contain_text("Saved scan is stale")
        expect(page.get_by_text("Odds updates are paused.", exact=True)).to_have_count(1)
        f.data["marketUpdates"] = "scheduled"
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(page.get_by_text("Odds updates are paused.", exact=True)).to_have_count(0)
        page.get_by_role("button", name="NBA", exact=True).click()
        expect(page.get_by_text("No games listed for this date.")).to_be_visible()
        page.get_by_role("group", name="Game date (ET)").locator('button[data-date="2026-12-27"]').click()
        expect(page.get_by_text("NBA Fixture Away 55", exact=True)).to_be_visible()
        page.get_by_role("group", name="Game date (ET)").locator('button[data-date="2026-12-26"]').click()
        page.get_by_role("button", name="NCAAB", exact=True).click()
        expect(page.get_by_text("No saved games in this view. The schedule may be incomplete.")).to_be_visible()
        nfl = page.get_by_role("button", name="NFL", exact=True)
        nfl.click()
        expect(nfl).to_have_attribute("aria-pressed", "true")
        expect(page.locator(".game-card")).to_have_count(2)
        page.get_by_role("button", name="Find a team").click()
        search = page.get_by_role("searchbox", name="Find a team")
        search.fill("NFL Fixture Away 99")
        expect(search).to_have_value("NFL Fixture Away 99")
        pending_card = page.locator(".game-card")
        expect(pending_card).to_have_count(1)
        expect(pending_card.locator(".game-status")).to_contain_text("Not evaluated · Awaiting odds")
        expect(pending_card.locator(".team-price")).to_have_count(0)
        page.get_by_role("checkbox", name="Web reports only").check()
        expect(page.locator(".game-card")).to_have_count(0)
        expect(page.get_by_role("button", name="Reset filters")).to_be_visible()
        page.get_by_role("checkbox", name="Web reports only").uncheck()
        expect(pending_card).to_have_count(1)
        pending_card.get_by_role("button", name="Add matchup to watchlist").click()
        page.get_by_role("link", name="Watchlist", exact=True).click()
        expect(page.locator(".game-card")).to_have_count(1)
        page.reload()
        expect(page.get_by_role("button", name="Remove matchup from watchlist")).to_be_visible()
        page.locator(".game-card-link").click()
        expect(page.get_by_text("No verified matchup briefing or current quote is shown yet.", exact=False)).to_be_visible()
        expect(page.locator(".pick-title")).to_have_text("Not evaluated")
        page.get_by_role("button", name="Remove matchup from watchlist").click()
        page.get_by_role("link", name="← Watchlist", exact=True).click()
        expect(page.get_by_text("Tap the bookmark on any game", exact=False)).to_be_visible()
        no_overflow(page)
        f.check()
    except Exception:
        print("FAILED coverage_and_watch:", page.url, page.locator("body").inner_text()[:1800], flush=True)
        page.screenshot(path=str(OUT / "coverage_and_watch-failure.png"), animations="disabled")
        raise
    finally:
        ctx.close()


def owner_history(browser):
    for width in (320, 390):
        ctx, page, fixture = make_page(browser, width=width, mobile=True)
        try:
            record = dict(selection="Florida International Panthers", away="Florida International Panthers",
                          home="App State Mountaineers", line=-2.5, odds=-110, verdict="lean", bookKey="fanduel",
                          cover=.53, market=.5, push=0, modelVersion="example", kickoff="2026-12-30T23:00Z",
                          capturedAt="2026-12-30T22:15Z", outcome="cover", awayScore=70, homeScore=65)
            history = dict(ncaab=dict(total=1, counts={"lean":{"cover":1}, "pass":{}}, recent=[record],
                                      excluded=0, skipped={"No venue":2}),
                           nba=dict(total=0, counts={"lean":{}, "pass":{}}, recent=[], excluded=0, skipped={}))
            page.route("**/api/performance", lambda route: fixture.reply(route, dict(leagues={}, forecastHistory=history)))
            page.route("**/api/learning", lambda route: fixture.reply(route, dict(segments={}, lessons=[],
                                                                                headToHead=dict(champion={}, challenger={}))))
            page.goto(ORIGIN + "/performance")
            panel = page.locator(".forecast-record")
            panel.locator("summary").last.click()
            panel.get_by_text("70 at", exact=False).wait_for()
            no_overflow(page)
            panel.get_by_role("button", name="NBA", exact=True).click()
            panel.get_by_text("No verified spreads", exact=False).wait_for()
            no_overflow(page)
        finally:
            ctx.close()


def owner_review(browser):
    for width in (320,390):
        ctx, page, fixture = make_page(browser, width=width, mobile=True, clock=True)
        try:
            row = fixture.data['leagues']['nba']['games'][0]
            row['kickoff'] = (NOW + timedelta(minutes=65)).isoformat()
            row['forecastStatus'] = dict(state='recorded',recordedAt=AT,review=dict(
                selection=row['home'],verdict='lean',bookKey='fanduel',line=-3.5,odds=-110,
                capturedAt=AT,expiresAt=row['kickoff'],cover=.56,market=.5,breakEven=.52381,
                push=0,changed=True,threshold=.02))
            page.goto(ORIGIN + '/games/nba/nba-0')
            review = page.locator('.owner-review')
            expect(review).to_contain_text('Saved lean')
            expect(review).to_contain_text('The line or price changed')
            expect(review).to_contain_text('56.0%')
            no_overflow(page)
            page.clock.fast_forward(66*60*1000)
            expect(review).to_have_count(0)
            assert not fixture.errors, fixture.errors
        finally:
            ctx.close()


def pick_presentation(browser):
    ctx, page, f = make_page(browser, width=390, mobile=True)
    try:
        f.data["recommendationsEnabled"] = True
        game_row = f.data["leagues"]["nfl"]["games"][0]
        f.data["marketUpdates"] = "scheduled"
        game_row.update(marketUpdates="scheduled", publishPicks=True, recommendationsEnabled=True, pick={
            "tier": "PLAY", "label": "PLAY", "market": "Spread", "modelValidated": True,
            "recommendationsEnabled": True, "selection": game_row["away"], "line": 3.5,
            "odds": -110, "bookKey": "fanduel", "why": "Synthetic validated pick fixture only.",
            "coverProbability": .56, "countercase": "Synthetic risk."
        })
        # A stored draft must never surface just because odds and a PLAY tier exist.
        other = f.data["leagues"]["nba"]["games"][0]
        other.update(publishPicks=False, recommendationsEnabled=False, pick=deepcopy(game_row["pick"]),
                     forecastStatus=dict(state='skipped',reason='No current spread was saved during the check.'))
        page.goto(ORIGIN + "/games")
        expect(page.locator(".game-card .pick-title").first).to_have_text("NFL Fixture Away 00 +3.5")
        expect(page.locator(".game-card .pick-price").first).to_have_text("Pick · Spread · -110 · FanDuel")
        expect(page.locator(".game-card .pick-play")).to_have_count(1)
        expect(page.get_by_text("No published pick", exact=True)).to_have_count(2)
        page.locator(".game-card-link").first.click()
        expect(page.locator(".hero .pick-title")).to_have_text("NFL Fixture Away 00 +3.5")
        expect(page.get_by_text("Synthetic validated pick fixture only.", exact=False)).to_be_visible()
        no_overflow(page)
        for offer in game_row["offers"]:
            offer["capturedAt"] = (NOW-timedelta(minutes=6)).isoformat()
        for path in ["/games", "/games/nfl/nfl-0"]:
            page.goto(ORIGIN + path)
            expect(page.get_by_text("No published pick", exact=True).first).to_be_visible()
            expect(page.locator(".pick-play")).to_have_count(0)
        for offer in game_row["offers"]:
            offer["capturedAt"] = AT
        # A direct link must respect the same gate, even if a draft has a PLAY tier.
        page.goto(ORIGIN + "/games/nba/nba-0")
        expect(page.locator(".hero .pick-title")).to_have_text("No published pick")
        expect(page.locator(".hero .pick-price")).to_have_count(0)
        expect(page.locator(".hero .pick-panel")).to_contain_text("Forecast skipped. No current spread")
        no_overflow(page)

        page.goto(ORIGIN)
        expect(page.locator(".today-group .pick-play")).to_have_count(1)
        expect(page.locator(".today-group").first).to_contain_text("Picks and leans")
        expect(page.locator(".today-index a").last).to_have_attribute("href", "/picks")
        expect(page.locator(".today-index")).to_contain_text("View all picks (1)")
        page.screenshot(path=str(OUT / "today-pick.png"))
        expect(page.get_by_text("Synthetic validated pick fixture only.", exact=False)).to_be_visible()
        page.get_by_role("button",name="NBA",exact=True).click()
        expect(page.locator(".today-group .pick-play")).to_have_count(0)
        page.goto(ORIGIN + "/picks")
        expect(page.locator(".picks-board .pick-play")).to_have_count(1)
        expect(page.get_by_text("Synthetic risk.", exact=True)).to_be_visible()
        no_overflow(page)
        page.get_by_role("button", name="NBA", exact=True).click()
        expect(page.get_by_text("No published picks", exact=True)).to_be_visible()
        expect(page.locator(".picks-board .pick-play")).to_have_count(0)
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def chat(browser):
    ctx, page, f = make_page(browser, mobile=True)
    try:
        page.goto(ORIGIN + "/ask?league=nfl&event=nfl-0")
        expect(page.get_by_role("button", name="Explain the research case")).to_be_enabled()
        page.get_by_role("button", name="Explain the research case").click()
        expect(page.get_by_text("Fixture answer for nfl-0:", exact=False)).to_be_visible()
        page.get_by_role("textbox", name="Question").fill("What changed?")
        f.failures["ask"] = 503
        page.get_by_role("button", name="Send").click()
        expect(page.get_by_role("alert")).to_contain_text("Fixture service unavailable")
        expect(page.get_by_role("textbox", name="Question")).to_have_value("What changed?")
        del f.failures["ask"]
        page.get_by_role("button", name="Send").click()
        expect(page.locator(".chat-turn")).to_have_count(2)
        page.reload()
        expect(page.locator(".chat-turn")).to_have_count(2)
        page.goto(ORIGIN + "/ask?league=nba&event=nba-0")
        expect(page.get_by_role("button", name="Explain the research case")).to_be_enabled()
        expect(page.locator(".chat-turn")).to_have_count(0)
        page.get_by_role("button", name="Explain the research case").click()
        expect(page.get_by_text("Fixture answer for nba-0:", exact=False)).to_be_visible()
        expect(page.get_by_text("Fixture answer for nfl-0:", exact=False)).to_have_count(0)
        page.get_by_role("button", name="Clear conversation").click()
        expect(page.locator(".chat-turn")).to_have_count(0)
        no_overflow(page)
        assert len(f.history[("nfl","nfl-0")]) == 2
        assert not f.history[("nba","nba-0")]
        f.check()
    except Exception:
        print("FAILED chat:", page.url, page.locator("body").inner_text()[:1800], flush=True)
        page.screenshot(path=str(OUT / "chat-failure.png"), animations="disabled")
        raise
    finally:
        ctx.close()



def research_cards(browser):
    ctx, page, f = make_page(browser, width=390, height=844, mobile=True)
    try:
        rows = [f.data['leagues'][league]['games'][0] for league in ('nba','nfl')]
        for row in rows:
            row['researchStatus'] = 'market_only'
            row['brief'] = {'move': None, 'web': {'kind':'web', 'observedAt':AT,
                'detail':'The home team played last night and has a second game in two days.',
                'sourceUrl':'https://example.invalid/report'}}
        rows[0]['brief']['move'] = {'kind':'spread','observedAt':AT, 'sourceUrl':'https://example.invalid/odds',
            'original':dict(rows[0]['offers'][0],line=-2), 'observed':rows[0]['offers'][0],
            'detail':'The home line moved from -2 to -3.5 at FanDuel.',
            'meaning':'The home side gives up 1.5 more points.', 'counterpoint':'Other books may differ.',
            'nextCheck':'Compare prices before tipoff.'}
        rows[0]['currentMarket']['books'] = {'draftkings':rows[0]['currentMarket']['books']['fanduel'],
                                             **rows[0]['currentMarket']['books']}
        page.goto(ORIGIN+'/discover')
        cards = page.locator('.discover-result .card-highlight')
        expect(cards).to_have_count(2)
        expect(cards.first).to_contain_text('AI summary')
        expect(cards.first).to_contain_text('No published pick')
        expect(page.locator('.discover-result .game-card-link').first).to_have_attribute('href','/games/nba/nba-0')
        assert cards.nth(1).bounding_box()['y'] < 760
        no_overflow(page)
        page.screenshot(path=str(OUT / 'research-cards.png'))
        cards.first.click()
        expect(page.get_by_role('region', name='Saved matchup findings')).to_contain_text('Compare prices')
        read = page.get_by_role('region', name='Saved matchup findings')
        expect(read.get_by_role('heading')).to_have_text(rows[0]['brief']['web']['detail'])
        expect(read.locator('.read-risk dd')).to_have_text('Other books may differ.')
        expect(read.get_by_text('What to watch', exact=True)).to_be_visible()
        no_overflow(page)
        read.screenshot(path=str(OUT / 'matchup-read.png'))
        expect(page.locator('.brief-detail a').first).to_have_attribute('href','https://example.invalid/report')
        page.get_by_role('button', name='Line history', exact=True).click()
        expect(page.get_by_role('tab', name='Market')).to_have_attribute('aria-selected','true')
        expect(page.locator('.market-chart select')).to_have_value('fanduel')
        chart = page.locator('.market-chart select')
        chart.select_option('draftkings')
        page.get_by_role('button', name='Line history', exact=True).click()
        expect(chart).to_have_value('fanduel')
        expect(page.get_by_role('tab', name='Market')).to_be_focused()
        for key, label in [('ArrowRight','Evidence'), ('ArrowRight','Overview'),
                           ('ArrowLeft','Evidence'), ('Home','Overview'), ('End','Evidence')]:
            page.keyboard.press(key)
            active = page.get_by_role('tab', name=label)
            expect(active).to_be_focused()
            expect(active).to_have_attribute('aria-selected','true')
            expect(page.get_by_role('tabpanel', name=label)).to_be_visible()
        page.keyboard.press('Tab')
        expect(page.get_by_role('tabpanel', name='Evidence')).to_be_focused()
        # Narrow viewport with enlarged research text and no history for the cited book.
        del rows[0]['currentMarket']['books']['fanduel']
        rows[0]['brief']['web']['sourceUrl'] = 'https://averylongsourcehostname.example.invalid/news'
        page.set_viewport_size({'width':320,'height':720})
        page.reload()
        expect(page.get_by_text('No saved history for this sportsbook.')).to_be_visible()
        expect(page.get_by_role('button', name='Line history', exact=True)).to_have_count(0)
        page.add_style_tag(content='.brief-detail p, .brief-detail a { font-size: 2rem !important }')
        links = page.locator('.brief-detail .source a')
        expect(links).to_have_count(2)
        assert all(link.bounding_box()['height'] >= 44 for link in links.all())
        no_overflow(page)
        rows[0]['webResearch'] = {'state':'stale'}
        page.reload()
        expect(page.locator('.brief-detail')).not_to_contain_text(rows[0]['brief']['web']['detail'])
        page.get_by_text('Earlier report · Out of date',exact=True).click()
        expect(page.locator('details.read-evidence')).to_contain_text(rows[0]['brief']['web']['detail'])
        no_overflow(page)
        del rows[0]['webResearch']
        page.goto(ORIGIN+'/?research=1')
        expect(page.locator('.card-highlight')).to_have_count(2)
        f.check()
    finally:
        ctx.close()


def discovery_and_comparison(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True)
    try:
        row = f.data["leagues"]["nfl"]["games"][0]
        row["matchupDepth"] = {"factors": [{"id": "nfl_matchup_efficiency", "status": "verified",
            "detail": "Fixture paired metrics", "sourceUrl": "https://example.invalid/stats", "observedAt": AT,
            "values": {"away": {"passOff": 0.1}, "home": {"passOff": -0.2}}}]}
        f.data["leagues"]["nfl"]["games"].append({**game("nfl", 88), "sample": True})
        page.goto(ORIGIN + "/discover")
        expect(page.get_by_role("heading",name="Today",exact=True)).to_be_visible()
        expect(page.locator(".discover-result")).to_have_count(3)
        assert f.hits["slate"] == 1 and not any(k.startswith("games/") for k in f.hits), f.hits
        page.get_by_role("button", name="NFL", exact=True).click()
        expect(page.locator(".discover-result")).to_have_count(1)
        page.locator(".discover-result .game-card-link").click()
        expect(page.get_by_role("table", name="Saved team statistics")).to_be_visible()
        expect(page.get_by_role("cell", name="0.100", exact=True)).to_be_visible()
        expect(page.get_by_role("cell", name="-0.200", exact=True)).to_be_visible()
        no_overflow(page)
        page.get_by_role("tab", name="Market").click()
        expect(page.get_by_role("table", name="Saved sportsbook quotes")).to_be_visible()
        expect(page.get_by_role("cell", name="-3.5 · -110")).to_be_visible()
        page.get_by_role("link", name="← Today", exact=True).click()
        expect(page.get_by_role("button", name="NFL", exact=True)).to_have_attribute("aria-pressed","true")
        expect(page.locator(".discover-result")).to_have_count(1)
        f.failures["slate"] = 401
        page.get_by_role("button", name="Refresh").click()
        expect(page.get_by_role("alert")).to_contain_text("Session expired")
        expect(page.locator(".discover-result")).to_have_count(0)
        f.check()
    finally:
        ctx.close()



def season_comparison(browser):
    ctx,page,f=make_page(browser,width=320,height=720,mobile=True)
    try:
        row=f.data["leagues"]["ncaab"]["games"][0]
        row['researchStatus']='market_only'
        stats=dict(games=14,through=(NOW-timedelta(days=1)).isoformat(),pace=68.1)
        row['seasonComparison']=dict(home=dict(stats,adjustedNet=8),away=dict(stats,adjustedNet=-2),
                                     observedAt=AT,sourceUrl='https://github.com/example')
        page.goto(ORIGIN+'/discover')
        card=page.locator('.game-card').filter(has_text='Season stats only')
        expect(card).to_contain_text('10.0 points per 100 possessions')
        no_overflow(page)
        card.locator('.game-card-link').click()
        panel=page.locator('.season-pair')
        expect(panel).to_contain_text('14 games')
        expect(panel).to_contain_text('68.1 possessions/game')
        expect(panel.locator('a')).to_have_attribute('href','https://github.com/example')
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def archived_team_form(browser):
    ctx,page,f=make_page(browser,width=320,height=720,mobile=True)
    try:
        row=f.data["leagues"]["ncaab"]["games"][0]
        row['researchStatus']='market_only'
        row['archiveForm']={side:dict(wins=wins,through=AT) for side,wins in [('away',5),('home',0)]}
        teams={side:dict(name=row[side],totalSaved=6,games=[
            dict(eventId=str(i),kickoff=(NOW-timedelta(days=i)).isoformat(),opponent='Opponent',
                 points=80 if side=='away' else 70,allowed=70 if side=='away' else 80) for i in range(6)])
            for side in ('home','away')}
        row['archiveHistory']=dict(state='available',season=2026,source='Archive fixture',
                                   observedAt=AT,coverageComplete=False,teams=teams)
        row['teamHistory']=dict(row['archiveHistory'],source='Separate fixture')
        page.goto(ORIGIN+'/discover')
        card=page.locator('.game-card').filter(has_text='Last 5 archived games')
        expect(card.locator('.form-record')).to_have_count(2)
        expect(card).to_contain_text('No published pick')
        no_overflow(page)
        card.locator('.game-card-link').click()
        panel=page.get_by_role('region',name='Recent team results')
        expect(panel.get_by_role('cell',name='5–0',exact=True)).to_be_visible()
        expect(panel.get_by_role('cell',name='0–5',exact=True)).to_be_visible()
        expect(panel).to_contain_text('Archive fixture')
        panel.get_by_role('button',name='Other saved finals').click()
        expect(panel).to_contain_text('Separate fixture')
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def watch_preferences(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True)
    try:
        f.events = [dict(kind="line_move", league=key, eventId=key+"-0", detail=key+" alert", savedAt=AT)
                    for key in ("nba","nfl")]
        page.goto(ORIGIN+"/games?league=nba")
        page.get_by_role("button",name="Add matchup to watchlist").first.click()
        page.get_by_role("link",name="Watchlist",exact=True).click()
        page.get_by_text("Manage alerts",exact=True).click()
        reports = page.get_by_role("checkbox", name="New research reports")
        expect(reports).not_to_be_checked()
        expect(page.get_by_role("checkbox",name="Player availability changes")).to_be_checked()
        reports.check()
        page.reload()
        page.get_by_text("Manage alerts",exact=True).click()
        expect(reports).to_be_checked()
        expect(page.get_by_role("button",name="Enable notifications")).to_be_disabled()
        no_overflow(page)
        page.screenshot(path=str(OUT / "watch-settings.png"),full_page=True)
        page.get_by_role("link",name="My updates").click()
        expect(page.get_by_text("nba alert",exact=True)).to_be_visible()
        expect(page.get_by_text("nfl alert",exact=True)).to_have_count(0)
        page.get_by_role("link",name="Open briefing").click()
        page.get_by_role("link",name="← Updates").click()
        expect(page.get_by_role("button",name="Watchlist only")).to_have_attribute("aria-pressed","true")
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def market_interactions(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True)
    try:
        books = f.data["leagues"]["nba"]["games"][0]["currentMarket"]["books"]
        books["fanduel"]["transitions"] = [
            dict(toLine=-2, toOdds=-115, at=(NOW-timedelta(hours=1)).isoformat()),
            dict(toLine=-3.5, toOdds=-110, at=AT),
        ]
        books["draftkings"] = {"latestSaved": dict(line=-3.5, odds=-105, observedAt=AT)}
        page.goto(ORIGIN + "/games/nba/nba-0")
        page.get_by_role("tab", name="Market").click()
        panel = page.locator(".market-layout")
        expect(panel.get_by_role("img")).to_have_count(1)
        expect(panel.locator(".point-reader")).to_contain_text("-3.5 · -110")
        panel.get_by_role("button", name="Previous observation").click()
        expect(panel.locator(".point-reader")).to_contain_text("-2 · -115")
        panel.get_by_role("button", name="Price", exact=True).click()
        expect(panel.locator(".quote-plot")).to_contain_text("3 saved points")
        panel.get_by_role("button", name="Previous observation").click()
        expect(panel.locator(".point-reader")).to_contain_text("-2 · -115")
        panel.locator("summary").click()
        expect(panel.locator(".quote-log li")).to_have_count(3)
        panel.locator("summary").click()
        no_overflow(page)
        panel.screenshot(path=str(OUT / "market-comparison.png"))
        panel.get_by_role("button", name="DraftKings").click()
        expect(panel.locator("select")).to_have_value("draftkings")
        expect(panel.locator(".point-reader")).to_contain_text("-3.5 · -105")
        expect(panel.get_by_role("img")).to_have_count(0)
        no_overflow(page)
        f.check()
    finally:
        ctx.close()


def history_charts(browser):
    ctx,page,f=make_page(browser,width=320,height=720,mobile=True)
    try:
        game=f.data["leagues"]["nfl"]["games"][0]
        def team(side):
            return {"name":game[side],"totalSaved":12,"games":[{"eventId":f"{side}-{i}","kickoff":(NOW-timedelta(days=i+1)).isoformat(),"opponent":f"Opponent {i}","points":20+i,"allowed":15+i,**({"historicalSpread":-3.5,"ats":"cover","historicalTotal":40,"totalResult":"under"} if i<3 else {})} for i in range(12)]}
        game["teamHistory"]={"state":"available","season":2026,"source":"Fixture historical source","sourceUrl":"https://example.invalid/history","observedAt":AT,"coverageComplete":False,"teams":{"home":team("home"),"away":team("away")}}
        page.goto(ORIGIN+"/games/nfl/nfl-0")
        panel=page.get_by_role("region",name="Recent team results")
        expect(panel).to_be_visible()
        expect(panel.locator(".history-games li")).to_have_count(10)
        expect(panel.get_by_role("cell",name="22.0")).to_have_count(2)
        expect(panel.get_by_role("cell",name="3–0–0 (3/5)",exact=True)).to_have_count(2)
        expect(panel.get_by_role("cell",name="0–3–0 (3/5)",exact=True)).to_have_count(2)
        panel.get_by_role("button",name="Last 10 saved").click()
        expect(panel.locator(".history-games li")).to_have_count(20)
        expect(panel.get_by_role("cell",name="24.5")).to_have_count(2)
        expect(panel.get_by_role("cell",name="3–0–0 (3/10)",exact=True)).to_have_count(2)
        panel.get_by_role("button",name="Season saved").click()
        expect(panel.get_by_role("cell",name="12",exact=True)).to_have_count(2)
        expect(panel.get_by_role("cell",name="25.5")).to_have_count(2)
        no_overflow(page)
        f.check()
    finally:
        ctx.close()

def auth_and_accessibility(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True, private=True)
    try:
        page.goto(ORIGIN + "/games")
        expect(page.get_by_role("textbox", name="Email")).to_be_visible()
        expect(page.get_by_role("heading", name="Sign in to Juju")).to_be_visible()
        expect(page.get_by_role("navigation")).to_have_count(0)
        assert not f.hits["slate"] and not f.hits["push/config"]
        page.screenshot(path=str(OUT / "welcome-320.png"))

        google = page.get_by_role("button", name="Sign in with Google")
        expect(google).to_be_visible()
        assert google.bounding_box()["height"] >= 44
        no_overflow(page)
        google.click()
        expect(page.get_by_text("Google sign-in did not complete. Try again or use your email.")).to_be_visible()
        assert f.hits["auth/google/start"] == 1 and "google_failed" not in page.url
        page.get_by_role("textbox", name="Email").fill("fixture@example.invalid")
        page.get_by_role("button", name="Email me a sign-in link").click()
        expect(page.get_by_text("Check your email for a one-time sign-in link.")).to_be_visible()
        checks_before_link = f.hits["auth/status"]
        page.goto(ORIGIN + "/?auth_fixture=1#access_token=fixture-magic-token&type=magiclink")
        page.wait_for_url(ORIGIN + "/")
        expect(page.get_by_role("button", name="Sign out")).to_be_visible()
        expect(page.get_by_role("heading",name="Today",exact=True)).to_be_visible()
        assert f.hits["auth/status"] == checks_before_link + 1
        expect(page.locator(".discover-result").first).to_be_visible()
        page.get_by_role("link",name="Games",exact=True).click()
        expect(page.locator(".game-card")).to_have_count(6)
        assert "access_token" not in page.url and f.hits["auth/email/link"] == 1
        page.get_by_role("button", name="Find a team").click()
        search = page.get_by_role("searchbox", name="Find a team")
        search.focus()
        page.keyboard.type("Fixture Away 00")
        expect(search).to_have_value("Fixture Away 00")
        expect(page.locator(".game-card")).to_have_count(3)
        assert parse_qs(urlsplit(page.url).query).get("q") == ["Fixture Away 00"]
        search.fill("")
        nba = page.get_by_role("button", name="NBA", exact=True)
        nba.focus()
        page.keyboard.press("Enter")
        expect(nba).to_have_attribute("aria-pressed", "true")
        expect(page.locator(".game-card")).to_have_count(2)
        contrast = page.evaluate(r"""() => {
          const luminance = rgb => rgb.slice(0,3).map(v=>{v/=255;return v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4})
            .reduce((sum,v,i)=>sum+v*[0.2126,0.7152,0.0722][i],0);
          const parts = value => (value.match(/[\d.]+/g)||[]).map(Number);
          return ['.game-card .team-name > span:last-child','.game-card .badge','.game-card .saved-label','.game-card .game-status > span:last-child','.game-card .card-cta','.slate-tools label']
            .map(selector=>{
              const el=document.querySelector(selector), foreground=parts(getComputedStyle(el).color);
              let node=el, background=[];
              while(node){const value=parts(getComputedStyle(node).backgroundColor);
                if(value.length>=3&&(value.length===3||value[3]===1)){background=value;break;}node=node.parentElement;}
              const a=luminance(foreground),b=luminance(background);
              return [selector,(Math.max(a,b)+0.05)/(Math.min(a,b)+0.05)];
            });
        }""")
        assert all(ratio >= 4.5 for _,ratio in contrast), contrast
        for label in ["Research updates", "Settings and diagnostics"]:
            rect = page.get_by_role("link", name=label).bounding_box()
            assert rect and min(rect["width"], rect["height"]) >= 44, (label, rect)
        watch = page.get_by_role("button", name="Add matchup to watchlist").first
        assert watch.bounding_box()["height"] >= 44
        watch.focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name="Remove matchup from watchlist")).to_have_attribute("aria-pressed", "true")
        sign_out = page.get_by_role("button", name="Sign out")
        rect = sign_out.bounding_box()
        assert rect and min(rect["width"], rect["height"]) >= 44
        before_logout = f.hits.copy()
        sign_out.click()
        expect(page.get_by_role("textbox", name="Email")).to_be_visible()
        expect(page.get_by_role("heading", name="Sign in to Juju")).to_be_visible()
        expect(page.get_by_role("navigation")).to_have_count(0)
        for endpoint in ("slate", "push/config"):
            assert f.hits[endpoint] == before_logout[endpoint]
        expect(page.locator(".game-card")).to_have_count(0)
        no_overflow(page)
        f.check()
    except Exception:
        print("FAILED auth_and_accessibility:", page.url, page.locator("body").inner_text()[:1800], flush=True)
        page.screenshot(path=str(OUT / "auth_and_accessibility-failure.png"), animations="disabled")
        raise
    finally:
        ctx.close()



def password_auth(browser):
    ctx, page, f = make_page(browser, width=320, height=720, mobile=True, private=True)
    f.password_enabled = True
    try:
        page.goto(ORIGIN + "/games")
        expect(page.get_by_role("heading", name="Sign in to Juju")).to_be_visible()
        expect(page.get_by_label("Password", exact=True)).to_be_visible()
        expect(page.get_by_role("button",name="Sign in with Google")).to_be_visible()
        assert not f.hits["slate"] and not f.hits["push/config"]
        no_overflow(page)
        page.get_by_label("Email",exact=True).fill("fixture@example.invalid")
        page.get_by_label("Password",exact=True).fill("wrong")
        page.get_by_role("button",name="Sign in",exact=True).click()
        expect(page.get_by_text("Email or password is incorrect.")).to_be_visible()
        assert not f.hits["slate"]
        page.get_by_role("button",name="Use email link").click()
        expect(page.get_by_role("button",name="Email me a sign-in link")).to_be_visible()
        page.get_by_role("button",name="Forgot or need a password?").click()
        expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
        page.get_by_role("button",name="Send reset link").click()
        expect(page.get_by_text("If this email is registered",exact=False)).to_be_visible()
        assert f.hits["auth/password/request"] == 1
        # Browser callback is verified by backend tests; simulate its clean
        # redirect plus HTTP-only pending-recovery cookie state here.
        f.recovery_pending = True
        page.goto(ORIGIN + "/?signin=password_reset")
        expect(page.get_by_role("heading",name="Set your password")).to_be_visible()
        assert "signin=" not in page.url
        assert not f.hits["slate"]
        page.get_by_label("Password",exact=True).fill("fixture-long-password")
        page.get_by_label("Confirm password",exact=True).fill("fixture-other-password")
        page.get_by_role("button",name="Set password").click()
        expect(page.get_by_text("Passwords do not match.")).to_be_visible()
        assert not f.hits["auth/password/complete"]
        page.get_by_label("Confirm password",exact=True).fill("fixture-long-password")
        page.get_by_role("button",name="Set password").click()
        expect(page.get_by_text("Password saved. Sign in with your email and new password.")).to_be_visible()
        assert f.hits["auth/password/complete"] == 1 and not f.hits["slate"]
        # Admin invite is a transient setup credential, not a signed-in app
        # session. The fragment disappears before rendering the form.
        page.goto(ORIGIN + "/#access_token=fixture-invite-token&refresh_token=private-fixture&type=invite")
        expect(page.get_by_role("heading",name="Set your password")).to_be_visible()
        assert "access_token" not in page.url and "refresh_token" not in page.url
        assert not f.hits["slate"]
        assert page.evaluate("!Object.values(localStorage).some(v=>v.includes('fixture-invite-token'))")
        page.get_by_label("Password",exact=True).fill("fixture-long-password")
        page.get_by_label("Confirm password",exact=True).fill("fixture-long-password")
        page.get_by_role("button",name="Set password").click()
        expect(page.get_by_text("Password saved. Sign in with your email and new password.")).to_be_visible()
        page.get_by_label("Email",exact=True).fill("fixture@example.invalid")
        page.get_by_label("Password",exact=True).fill("fixture-long-password")
        page.get_by_role("button",name="Sign in",exact=True).click()
        expect(page.get_by_role("button",name="Sign out")).to_be_visible()
        expect(page.get_by_role("heading",name="Today",exact=True)).to_be_visible()
        assert f.hits["auth/password/login"] == 2
        page.get_by_role("button",name="Sign out").click()
        expect(page.get_by_role("heading",name="Sign in to Juju")).to_be_visible()
        no_overflow(page)
        f.check()
    except Exception:
        page.screenshot(path=str(OUT / "password-auth-failure.png"), animations="disabled")
        raise
    finally:
        ctx.close()


def main():
    with sync_playwright() as p:
        for name in ("chromium", "webkit"):
            browser = getattr(p, name).launch()
            try:
                if name == "chromium":
                    visual(browser)
                large_slate(browser, name)
                failures(browser, name)
                coverage_and_watch(browser)
                pick_presentation(browser)
                owner_review(browser)
                owner_history(browser)
                chat(browser)
                discovery_and_comparison(browser)
                research_cards(browser)
                watch_preferences(browser)
                market_interactions(browser)
                history_charts(browser)
                season_comparison(browser)
                archived_team_form(browser)
                auth_and_accessibility(browser)
                password_auth(browser)
                print(f"PASS {name}: 66-game slate, lazy detail, cache, failures, timeout, coverage, watchlist, scoped chat, email auth, keyboard and touch targets", flush=True)
            finally:
                browser.close()
    (OUT / "performance.json").write_text(json.dumps(METRICS, indent=2) + "\n")
    print(json.dumps(METRICS, indent=2))
    assert not VISUAL_FAILURES, "\n".join(VISUAL_FAILURES)


if __name__ == "__main__":
    main()
