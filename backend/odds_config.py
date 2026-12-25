"""Shared Odds API coverage, sharp-book, and paid-tier credit defaults."""
import os

REGIONS = ('us', 'eu')
SHARP_BOOK = 'pinnacle'
US_BOOKS = (
    'draftkings', 'fanduel', 'betmgm', 'williamhill_us', 'caesars',
    'espnbet', 'betrivers', 'fanatics', 'bovada',
)
BOOKS = frozenset((*US_BOOKS, SHARP_BOOK))
BOOK_NAMES = {
    'draftkings': 'DraftKings',
    'fanduel': 'FanDuel',
    'betmgm': 'BetMGM',
    'williamhill_us': 'Caesars',
    'caesars': 'Caesars',
    'espnbet': 'ESPN Bet',
    'betrivers': 'BetRivers',
    'fanatics': 'Fanatics',
    'bovada': 'Bovada',
    'pinnacle': 'Pinnacle',
}
DEFAULT_DAILY_CREDIT_LIMIT = 650
DEFAULT_MONTHLY_CREDIT_LIMIT = 19000
MARKET_KEYS = {
    'all': 'h2h,spreads,totals',
    'spreads': 'spreads',
    'totals': 'totals',
    'spreads,totals': 'spreads,totals',
    'h2h': 'h2h',
}


def daily_credit_limit():
    return int(os.getenv('ODDS_DAILY_CREDIT_LIMIT', str(DEFAULT_DAILY_CREDIT_LIMIT)))


def monthly_credit_limit():
    return int(os.getenv('ODDS_MONTHLY_CREDIT_LIMIT', str(DEFAULT_MONTHLY_CREDIT_LIMIT)))


def odds_credit_cost(markets):
    keys = MARKET_KEYS.get(markets, markets)
    return len(REGIONS) * len([part for part in keys.split(',') if part])
