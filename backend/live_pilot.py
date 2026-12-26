"""Run one private pregame spread check. No retries, scheduling, or picks."""
import json
import os
from collections import Counter

from .nba_injuries import collect_report
from .providers import ProviderError, Providers, quote_status
from .scan import collect
from .store import BudgetExceeded, Store

LEAGUES = ('nfl', 'nba', 'ncaab')
FREE_STATUS = 'https://api.the-odds-api.com/v4/sports/'


def available_credits(client):
    key = os.getenv('ODDS_API_KEY')
    if not key:
        raise ProviderError('Odds credentials are not configured.')
    from .collection_control import controlled_odds, quota_status_url
    _, headers = controlled_odds(client, quota_status_url(key), 'quota-status', 0, {})
    headers = {k.lower(): v for k, v in headers.items()}
    try:
        remaining = int(headers['x-requests-remaining'])
        usage = int(headers['x-requests-last'])
    except (KeyError, ValueError, TypeError):
        raise ProviderError('Provider quota could not be verified; no paid calls sent.') from None
    if remaining < 0 or usage != 0:
        raise ProviderError('Provider did not confirm a free quota check; stopped.')
    return remaining


def run(client, scan=collect, nba_report=collect_report):
    remaining = available_credits(client)
    minimum = len(LEAGUES)
    if remaining < minimum:
        raise BudgetExceeded('Not enough credits for all three leagues. No paid calls sent.')
    start = client.clock()
    before = client.store.usage('odds', start)
    limits = [(i, int(os.getenv(k, default))) for i,k,default in (
        ('dailyReservedCredits','ODDS_DAILY_CREDIT_LIMIT','650'),
        ('monthlyReservedCredits','ODDS_MONTHLY_CREDIT_LIMIT','19000'))]
    if any(before[i] + minimum > cap for i,cap in limits):
        raise BudgetExceeded('No room for all three leagues within Juju’s credit cap.')
    result = {'market':'spreads','initialCreditsRemaining':remaining,'leagueChecks':{},
              'recommendationsEnabled':False,'checkStartedAt':start.isoformat()}
    for league in LEAGUES:
        try:
            scan(client, league=league, market='spreads')
        except (ProviderError, BudgetExceeded, ValueError) as err:
            result['stoppedAfterError'] = str(err)
            break
        snap = client.store.latest('odds', f'{league}:spreads')
        if snap is None:
            result['leagueChecks'][league] = {'status':'unavailable'}
            continue
        rows = snap['data']['quotes']
        now = client.clock()
        quotes = Counter(quote_status(q, now) for q in rows)
        fresh = {q['eventId'] for q in rows if quote_status(q,now) == 'current'}
        result['leagueChecks'][league] = {'status':'saved','capturedAt':snap['ingestedAt'],
            'events':len({q['eventId'] for q in rows}),'freshEvents':len(fresh),'quoteStates':dict(quotes)}
    if 'nba' in result['leagueChecks']:
        try:
            report = nba_report(client.store, client.clock())
            result['nbaInjuryReport'] = {'publishedAt':report['publishedAt'], 'listedPlayers':len(report['rows'])}
        except (ProviderError, ValueError, OSError):
            result['nbaInjuryReport'] = {'status':'unverified'}
    after = client.store.usage('odds', client.clock())
    result['oddsCreditsReserved'] = (after['monthlyReservedCredits'] - before['monthlyReservedCredits']
        if start.strftime('%Y-%m') == client.clock().strftime('%Y-%m') else None)
    last = client.store.latest('odds')
    if last:
        result['lastReportedCreditsRemaining'] = last['data']['providerQuota']['x-requests-remaining']
    return result


if __name__ == '__main__':
    try:
        print(json.dumps(run(Providers(Store(os.getenv('RESEARCH_DB_PATH','.data/research.sqlite')))),indent=2))
    except (ProviderError, BudgetExceeded, ValueError) as exc:
        raise SystemExit(str(exc)) from None
