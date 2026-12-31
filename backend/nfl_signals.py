"""Private game-day NFL inputs. No odds requests or forecast writes."""
from datetime import timedelta

from .nfl_matchup_stats import ET, TEAMS, adjusted_totals, eligible_history, fetch_matchup_stats
from .providers import timestamp
from .spread_replay import number

PROVIDER = 'private-nfl-matchups'
EXTRA = (('rush', 'rushing_epa', 'carries'), ('interception', 'passing_interceptions', 'attempts'))


def extra_totals(source, season, week, now):
    # Apply the existing prior-week identity and duplicate checks independently
    # so missing optional fields cannot discard passing or sack histories.
    result = {}
    for name, numerator, denominator in EXTRA:
        def measure(r):
            n, d = number(r.get(numerator)), number(r.get(denominator))
            valid = (n is not None and d is not None and d.is_integer() and 1 <= d <= 100
                     and (abs(n) <= 150 if name == 'rush' else n.is_integer() and 0 <= n <= d))
            return (n, d) if valid else None
        history = eligible_history(source.schedule, source.stats, season, week, now, measure=measure)
        adjusted = adjusted_totals(history)[0]
        for team, data in adjusted.items():
            if data['games'] >= 6:
                result.setdefault(team, {}).update({name+'Off': data['passOff'],
                                                     name+'Allowed': data['passAllowed']})
    return result


def collect(client):
    """Cache one matched public-data snapshot per game day, retry failures hourly."""
    now = client.clock()
    day = now.astimezone(ET).date()
    target = day.isoformat()
    db = client.store
    snap = db.latest('odds', 'nfl:spreads')
    if not snap or snap['data'].get('sample'):
        return dict(status='no_schedule')
    games = {}
    for q in snap['data'].get('quotes', []):
        tip = timestamp(q.get('kickoff'))
        if (q.get('league') == 'nfl' and q.get('market') == 'Spread' and q.get('eventId')
                and tip and tip.astimezone(ET).date() == day and tip > now + timedelta(minutes=75)
                and q.get('home') in TEAMS and q.get('away') in TEAMS):
            row = {k:q[k] for k in ('eventId','home','away','league','kickoff')}
            games[tuple(row.values())] = row
    if not games:
        return dict(status='no_upcoming_games')
    prior = db.latest(PROVIDER, target)
    if prior:
        from .pregame_features import same_game
        if all(any(same_game(r, g) for r in prior['data']['rows']) for g in games.values()):
            return dict(status='cached', games=len(games))
    last = db.latest(PROVIDER+'-attempt', target)
    if last and now - timestamp(last['ingestedAt']) < timedelta(hours=1):
        return dict(status='cooldown')
    db.save(PROVIDER+'-attempt', target, {}, now)
    source = fetch_matchup_stats(client.transport, client.clock, day)
    checked = client.clock()
    rows, cache = [], {}
    season = str(day.year - int(day.month < 3))
    for row in games.values():
        stats = source.for_game(row, checked)
        if not stats or checked - source.observed > timedelta(days=7):
            continue
        week = str(stats['week'] + 1)
        if week not in cache:
            cache[week] = extra_totals(source, season, week, checked)
        for team, values in stats['teams'].items():
            values.update(cache[week].get(TEAMS[team], {}))
        rows.append(dict(row, nflMatchupStats=stats))
    if not rows:
        return dict(status='unverified')
    db.save(PROVIDER, target, dict(rows=rows, recommendationsEnabled=False), client.clock())
    return dict(status='saved', games=len(rows))


def wind(reader, row, cutoff):
    """Use only a saved, valid outdoor kickoff forecast for this fixture."""
    from .pregame_features import https, numeric, ref
    items = reader.asof('verified-context', 'nfl:'+row['eventId'], cutoff)
    if not items:
        return None
    item = items[0]
    data = item['data']
    if (data.get('teams') != [row['away'], row['home']]
            or timestamp(data.get('kickoff')) != timestamp(row['kickoff'])):
        return None
    entries = [e for e in data.get('entries', []) if isinstance(e,dict) and e.get('kind')=='weather']
    if len(entries) != 1:
        return None
    entry = entries[0]
    metrics = entry.get('weatherMetrics') or {}
    at, until = timestamp(entry.get('observedAt')), timestamp(entry.get('validThrough'))
    if (isinstance(metrics,dict) and metrics.get('roof') in ('outdoor','open')
            and numeric(metrics.get('windMph'),0,130)
            and https(entry.get('secondaryUrl')) and str(entry.get('url')).startswith('https://api.weather.gov/gridpoints/')
            and at and until and cutoff-timedelta(hours=12) <= at <= timestamp(item['ingestedAt'])
            and cutoff < until <= timestamp(row['kickoff'])):
        return metrics['windMph'], ref(item,entry['observedAt'])
    return None
