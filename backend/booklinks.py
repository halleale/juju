"""Only bookmaker game-page destinations, no bet slip, affiliate params or side effects."""
from urllib.parse import urlsplit

BOOK_HOSTS = {
    'draftkings': {'sportsbook.draftkings.com'},
    'fanduel': {'sportsbook.fanduel.com', 'sportsbook.ny.fanduel.com', 'sportsbook.nj.fanduel.com'},
    'betmgm': {'sports.betmgm.com', 'sports.ny.betmgm.com', 'sports.nj.betmgm.com'},
}


def game_link(book, value):
    if not isinstance(value, str) or len(value)>300 or not value.isascii() or any(c.isspace() for c in value):
        return None
    try:
        p=urlsplit(value)
        if (p.scheme!='https' or p.netloc not in BOOK_HOSTS.get(book,set()) or
                p.username or p.password or p.query or p.fragment or not p.path.startswith('/')):
            return None
        # Keep only explicit event/game-details path patterns, not market, bet slip, redirects or encoded URLs.
        import re
        routes={
            'draftkings': r'/(?:event|game)/(?:[A-Za-z0-9_-]+/)?[A-Za-z0-9_-]+/?',
            'fanduel': r'/(?:basketball|football)/[A-Za-z0-9_-]+/[A-Za-z0-9_-]*[0-9][A-Za-z0-9_-]*/?',
            'betmgm': r'/en/sports/(?:events?|event-details)/[A-Za-z0-9_-]+/?',
        }
        return value if re.fullmatch(routes[book],p.path) else None
    except (KeyError, ValueError):
        return None
