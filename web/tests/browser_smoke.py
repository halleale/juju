import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from datetime import datetime, timezone, timedelta
now=datetime.now(timezone.utc)
ts=now.isoformat()
kick=(now+timedelta(hours=2)).isoformat()
market={'state':'observed','bookCount':2,'consensus':{'firstSavedLine':-2,'currentLine':-3.5,'lineMove':-1.5},'books':{'fanduel':{'firstSaved':{'line':-2,'odds':-110,'observedAt':(now-timedelta(hours=2)).isoformat()},'latestSaved':{'line':-3.5,'odds':-110,'observedAt':ts}}}}
game={'decisionKey':'nfl:x','league':'nfl','eventId':'x','home':'Baltimore Ravens','away':'Cincinnati Bengals','kickoff':kick,'savedAt':ts,'researchStatus':'sourced','verdictLabel':'Saved research','featuredOffer':{'bookKey':'fanduel','selection':'Baltimore Ravens','line':-3.5,'odds':-110,'capturedAt':ts},'offers':[{'bookKey':'fanduel','selection':'Baltimore Ravens','line':-3.5,'odds':-110},{'bookKey':'fanduel','selection':'Cincinnati Bengals','line':3.5,'odds':-110}], 'currentMarket':market,'reasoning':{'thesis':'The saved spread has moved toward Baltimore. More context is needed.','countercase':'Player availability is unresolved.','mode':'deterministic','citations':[]},'latestReeval':{'at':ts,'trigger':'line_move'},'nextCheck':{'kind':'injury','detail':'Awaiting verified availability','status':'open'}}
ops={'healthy':True,'alerts':[],'receipts':[],'worker':{'status':'running'}}
pending={**game,'decisionKey':'schedule:y','eventId':'y','home':'Miami Dolphins','away':'New York Jets','scheduleOnly':True,'offers':[],'featuredOffer':None,'researchStatus':'not_evaluated'}
group={'league':'nfl','title':'NFL','games':[game,pending],'upcoming':[],'coverage':{'marketSnapshotStatus':'observed','marketSnapshotAt':ts,'upcomingBriefs':1,'withVerifiedContext':1,'marketOnly':0},'marketSnapshotStatus':'observed','marketSnapshotAt':ts}
slate={'generatedAt':ts,'recommendationsEnabled':False,'demoFixtures':False,'message':'','leagues':{'nfl':group},'oddsConfigured':True,'webResearch':{'configured':True,'state':'ready'}}
event={'kind':'market_move','league':'nfl','eventId':'x','home':game['home'],'away':game['away'],'savedAt':ts,'detail':'Stored line moved.'}
perf={'generatedAt':ts,'leagues':{'nfl':{'gradedDecisions':3}},'postmortem':None,'proposal':None,'ops':ops}
mdl={'version':'v1','samples':2,'meanClv':None,'brier':.25,'roi':None,'winRate':None}
lab={'generatedAt':ts,'segments':{'nfl':{'league':'nfl','gradedOffers':3,'winRate':.5,'meanClv':.1,'roi':None,'prospective':{'registeredGames':3,'forecastedGames':2,'abstainedGames':1,'pendingGrades':0,'pushes':0,'abstentionReasons':{},'models':[{'modelVersion':'v1','samples':2,'brier':.25,'marketBrier':.26,'logLoss':.7,'marketLogLoss':.71}]}}},'headToHead':{'champion':mdl,'challenger':mdl,'minSamples':30,'promotionEligible':False},'lessons':[],'promotions':[]}
bank={'settings':{'bankroll':100,'unitSize':1,'kellyFraction':0,'maxDailyUnits':0}}
turns=[]
def mock(route):
 path=route.request.url.split('/api/')[-1].split('?')[0]
 if path=='ask/history':
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'memoryEnabled':True,'turns':turns}));return
 if path=='ask/clear':
  turns.clear(); route.fulfill(status=200,content_type='application/json',body=json.dumps({'memoryEnabled':True,'turns':[]}));return
 if path=='ask':
  reply={'answer':'Saved research response. No validated recommendation.','citations':[],'recommendationsEnabled':False,'demoFixtures':False,'memoryEnabled':True}
  turns.append({'question': route.request.post_data_json['question'],'reply':reply})
  route.fulfill(status=200,content_type='application/json',body=json.dumps({**reply,'turns':turns}));return
 data={'auth/status':{'loginEnabled':False,'loopbackDev':True},'slate':slate,'push/config':{'enabled':False,'publicKey':None},'games/nfl/x':game,'games/nfl/y':pending,'feed':{'generatedAt':ts,'events':[event],'ops':ops},'ask':{'answer':'Saved research response. No validated recommendation.','citations':[],'recommendationsEnabled':False,'demoFixtures':False},'performance':perf,'learning':lab,'bankroll':bank}.get(path,{})
 route.fulfill(status=200,content_type='application/json',body=json.dumps(data))
with sync_playwright() as p:
 browser=p.chromium.launch(args=['--no-sandbox'],executable_path=os.getenv('JUJU_BROWSER_EXECUTABLE') or None)
 shots=Path(os.environ.get('JUJU_SCREENSHOTS','/tmp/juju-screenshots'));shots.mkdir(parents=True,exist_ok=True)
 for w,h in [(390,844),(1280,900),(320,720)]:
  page=browser.new_page(viewport={'width':w,'height':h})
  errors=[]
  page.on('pageerror',lambda e: errors.append(str(e)))
  turns.clear()
  page.route('**/api/**',mock)
  page.route('https://a.espncdn.com/**', lambda route: route.fulfill(status=404,body='Missing test asset'))
  page.goto('http://127.0.0.1:5173/games')
  expect(page.get_by_role('group',name='Game date (ET)')).to_be_visible()
  if not page.get_by_role('button',name='Add matchup to watchlist').count():
   page.get_by_role('button',name='All upcoming',exact=True).click()
  page.get_by_role('button',name='Find a team').click()
  page.get_by_role('searchbox',name='Find a team').fill('Dolphins')
  expect(page.get_by_text('Miami Dolphins',exact=True)).to_be_visible()
  expect(page.get_by_text('Baltimore Ravens',exact=True)).to_have_count(0)
  page.get_by_role('link',name='View matchup',exact=False).click()
  expect(page.get_by_text('No verified matchup briefing or current quote is shown yet.',exact=False)).to_be_visible()
  page.get_by_role('link',name='← Games').click()
  page.get_by_role('searchbox',name='Find a team').fill('')
  expect(page.get_by_text('Baltimore Ravens',exact=True)).to_be_visible()
  page.get_by_role('button',name='Add matchup to watchlist').first.click()
  page.get_by_role('link',name='Watchlist',exact=True).click()
  expect(page.get_by_role('heading',name='Watchlist',exact=True)).to_be_visible()
  page.reload()
  expect(page.get_by_role('button',name='Remove matchup from watchlist')).to_be_visible()
  page.screenshot(path=str(shots / f'home-{w}.png'),full_page=True)
  assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), f'home overflow {w}'
  page.locator('.game-card-link').first.click()
  expect(page.get_by_text('Research activity',exact=True)).to_be_visible()
  page.get_by_role('tab',name='Market').click()
  expect(page.get_by_text('Saved line movement',exact=True)).to_be_visible()
  page.screenshot(path=str(shots / f'game-{w}.png'),full_page=True)
  assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), f'market overflow {w}'
  page.get_by_role('button',name='Ask Juju about this game').click()
  page.get_by_role('button',name='Explain the research case').click()
  expect(page.get_by_text('Saved research response. No validated recommendation.')).to_be_visible()
  page.reload()
  page.get_by_role('button',name='Ask Juju about this game').click()
  expect(page.get_by_text('Saved research response. No validated recommendation.')).to_be_visible()
  page.get_by_role('button',name='Clear conversation').click()
  expect(page.get_by_text('Saved research response. No validated recommendation.')).to_have_count(0)
  page.goto('http://127.0.0.1:5173/performance')
  expect(page.get_by_text('Validation against the market')).to_be_visible()
  page.screenshot(path=str(shots / f'results-{w}.png'),full_page=True)
  assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), f'results overflow {w}'
  page.goto('http://127.0.0.1:5173/settings')
  expect(page.get_by_role('heading',name='Data and research')).to_be_visible()
  expect(page.get_by_role('button',name='Reload saved coverage')).to_be_visible()
  expect(page.get_by_role('button',name='Enable notifications')).to_be_disabled()
  page.goto('http://127.0.0.1:5173/feed')
  page.get_by_role('button',name='Watchlist only').click()
  expect(page.get_by_text('Stored line moved.')).to_be_visible()
  assert not errors, errors
  print(f'PASS {w}x{h}: watchlist, game, market, Ask, results, settings, feed; no runtime errors',flush=True)
  page.close()
 browser.close()

