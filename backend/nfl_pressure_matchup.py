"""Research-only pass pressure splits from an audited, point-in-time charting input.

The nflverse Participation dictionary has a direct `was_pressure` flag, but
FTN-supplied Participation is published after the postseason, not in-season.
The separately updated FTN Charting release lists blitzers and pass rushers
but not pressure. Neither is a live pressure feed; never substitute sacks.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from .nfl_matchup_stats import TEAMS, kickoff
from .providers import timestamp

PARTICIPATION = 'https://nflreadr.nflverse.com/articles/dictionary_participation.html'
CHARTING = 'https://nflreadr.nflverse.com/articles/dictionary_ftn_charting.html'
AVAILABILITY = 'https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html'
WINDOW = timedelta(days=56)
RECENCY = timedelta(days=21)
MIN_GAMES = 4
MIN_DROPBACKS = 80
MIN_SPLIT = 40
MIN_COVERAGE = .8


def _time(value):
    if isinstance(value, datetime):
        return value if value.utcoffset() is not None else None
    return timestamp(value)


def _integer(value, floor, ceiling):
    return type(value) is int and floor <= value <= ceiling


def _source(label, url):
    if not isinstance(label, str) or not label.strip() or not isinstance(url, str):
        return None
    try:
        addr = urlsplit(url)
        if addr.scheme == 'https' and addr.hostname and not (addr.username or addr.password or addr.query or addr.fragment):
            return {'name': label.strip(), 'url': url}
    except ValueError:
        pass
    return None


def _rate(count, base):
    return round(count/base, 4) if base else None


def _status(reason):
    return {'status': 'unavailable', 'reason': reason, 'usedInForecast': False, 'matchups': [],
            'sourceNotes': {'participation': PARTICIPATION, 'charting': CHARTING, 'availability': AVAILABILITY}}


class PressureMatchup:
    """Accept a full audited census of game/dropback IDs, LEFT joined to charting.

    `census` rows: game_id, play_id (positive int), offense_team, defense_team,
    observed_at. Filter the supplied census to actual dropbacks (including
    sacks and scrambles, excluding spikes/kneels and no-plays); don't use a
    pressure feed itself as the denominator.

    `charts` rows: same IDs and teams plus observed_at, was_pressure (bool or
    None), n_blitzers (int or None), n_pass_rushers (int or None). The flags
    have separate meanings. In particular zero charted blitzers is *not*
    identical to four-or-fewer pass rushers. Same-season, previous completed
    weeks only, reviewed source definition, no future revisions used before
    their own date of availability. Supply actual first-observed timestamps
    from retained snapshots, not kickoff, HTTP Last-Modified or today's
    download time relabeled as historical. Distinct chart revisions are
    selected as-of the cutoff; contradictory same-time copies fail closed.
    The schedule uses the existing nflverse schema.
    """

    def __init__(self, schedule, census=(), charts=(), *, source_name=None, source_url=None):
        self.schedule = tuple(schedule)
        self.source = _source(source_name, source_url)
        self.census = self._index(census)
        self.charts = self._index(charts)

    @staticmethod
    def _index(rows):
        indexed = defaultdict(lambda: defaultdict(list))
        for row in rows:
            if not isinstance(row, dict):
                continue
            g, p = row.get('game_id'), row.get('play_id')
            at = _time(row.get('observed_at'))
            if isinstance(g, str) and g and _integer(p, 1, 999_999) and at:
                indexed[g][p].append((at, dict(row)))
        return indexed

    @staticmethod
    def _as_of(versions, earliest, checked, fields):
        valid = [(t, row) for t, row in versions if earliest <= t <= checked]
        if not valid:
            return None
        newest = max(t for t, _ in valid)
        matching = [row for t, row in valid if t == newest]
        base = matching[0]
        def value(row, f):
            v = row.get(f)
            return type(v), v   # True does not equal integer 1 under the contract.
        if any(tuple(value(row, f) for f in fields) != tuple(value(base, f) for f in fields)
               for row in matching[1:]):
            return None
        return newest, base

    def for_game(self, row, checked):
        checked, tip = _time(checked), _time(row.get('kickoff'))
        away, home = (TEAMS.get(row.get(k)) for k in ('away', 'home'))
        if not checked or not tip or checked >= tip or not all((home, away)):
            return _status('Pregame cutoff or matchup could not be verified.')
        targets = [g for g in self.schedule if g.get('away_team') == away and g.get('home_team') == home
                   and g.get('game_type') == 'REG' and (start := kickoff(g))
                   and abs(start - tip) <= timedelta(minutes=2)]
        if len(targets) != 1 or checked >= kickoff(targets[0]):
            return _status('Pregame kickoff could not be matched to one regular-season game.')
        try:
            target = targets[0]
            week = int(target['week'])
            season = int(target['season'])
        except (ValueError, TypeError, KeyError):
            return _status('Season and week could not be verified.')
        if not self.source or not self.charts:
            return _status('No audited in-season charted pressure feed; sacks are not a pressure substitute.')
        eligible = defaultdict(list)
        for g in self.schedule:
            try:
                start = kickoff(g)
                if (g['game_type'] == 'REG' and int(g['season']) == season and int(g['week']) < week
                    and g['game_id'] != target['game_id'] and g['away_team'] != g['home_team']
                    and start and checked-WINDOW <= start <= checked-timedelta(hours=24)
                    and all(0 <= int(g[f'{side}_score']) <= 200 for side in ('away','home'))):
                    eligible[g['game_id']].append((start, g))
            except (ValueError, TypeError, KeyError):
                continue

        counts = defaultdict(Counter)
        seen = defaultdict(set)
        potential = defaultdict(set)
        latest = {}
        observations = defaultdict(list)
        teams = set(TEAMS.values())
        for gid, scheduled in eligible.items():
            if len(scheduled) != 1:
                continue
            start, game = scheduled[0]
            a,h = game['away_team'], game['home_team']
            if not {a,h} <= teams:
                continue
            earliest = start + timedelta(hours=6)  # exclude plausible in-game/partial observations
            for u, v in ((a,h),(h,a)):
                potential[('offense',u)].add(gid)
                potential[('defense',v)].add(gid)
            for pid, versions in self.census.get(gid, {}).items():
                snap = self._as_of(versions, earliest, checked, ('offense_team','defense_team'))
                if not snap:
                    continue
                census_at, drop = snap
                o,d = drop.get('offense_team'), drop.get('defense_team')
                if (o,d) not in ((a,h),(h,a)):
                    continue
                keys = [('offense',o), ('defense',d)]
                for key in keys:
                    counts[key]['dropbacks'] += 1
                fields = ('offense_team','defense_team','was_pressure','n_blitzers','n_pass_rushers')
                read = self._as_of(self.charts.get(gid, {}).get(pid, ()), earliest, checked, fields)
                if not read:
                    continue
                at, chart = read
                if (chart.get('offense_team'),chart.get('defense_team')) != (o,d):
                    continue
                pressed, blitzers, rushers = (chart.get(k) for k in fields[2:])
                if type(pressed) is not bool:
                    continue
                has_blitz = _integer(blitzers, 0, 11)
                has_rush = _integer(rushers, 0, 11)
                inconsistent = has_blitz and has_rush and blitzers > rushers
                for key in keys:
                    seen[key].add(gid)
                    latest[key] = max(latest.get(key, start), start)
                    observations[key].append(max(census_at, at))
                    n = counts[key]
                    n['pressureBase'] += 1
                    n['pressure'] += pressed
                    if has_blitz and not inconsistent:
                        n['blitzKnown'] += 1
                        n['blitzDesign'] += blitzers > 0
                        if not blitzers:
                            n['noBlitzBase'] += 1
                            n['noBlitzPressure'] += pressed
                    if has_rush and not inconsistent:
                        n['rushKnown'] += 1
                        if rushers <= 4:
                            n['fourBase'] += 1
                            n['fourPressure'] += pressed

        def profile(key):
            n = counts[key]
            g, expected_games = len(seen[key]), len(potential[key])
            base = n['pressureBase']
            coverage = _rate(base, n['dropbacks'])
            enough = (g >= MIN_GAMES and expected_games and g/expected_games >= MIN_COVERAGE
                      and base >= MIN_DROPBACKS and n['dropbacks']
                      and base/n['dropbacks'] >= MIN_COVERAGE and latest[key] >= checked-RECENCY)
            no_blitz, four = n['noBlitzBase'], n['fourBase']
            def expose(k, joint, num):
                if not (enough and n[joint]/base >= MIN_COVERAGE and n[k] >= MIN_SPLIT):
                    return None
                return _rate(n[num], n[k])
            return {'games': g, 'eligibleGames': expected_games, 'dropbacks': n['dropbacks'],
                    'chartedDropbacks': base, 'chartCoverage': coverage,
                    'pressureRate': _rate(n['pressure'], base) if enough else None,
                    'noBlitzPressureRate': expose('noBlitzBase','blitzKnown','noBlitzPressure'),
                    'noBlitzDropbacks': no_blitz, 'blitzAndPressureCharted': n['blitzKnown'],
                    'blitzRateOnJointCharted': _rate(n['blitzDesign'], n['blitzKnown'])
                        if enough and n['blitzKnown']/base >= MIN_COVERAGE else None,
                    'fourOrFewerPressureRate': expose('fourBase','rushKnown','fourPressure'),
                    'fourOrFewerDropbacks': four, 'rushCountAndPressureCharted': n['rushKnown']}

        names = {away: row['away'], home: row['home']}
        matchups = []
        for o,d in ((away,home),(home,away)):
            pk, dk = ('offense',o),('defense',d)
            allowed, generated = profile(pk), profile(dk)
            available = allowed['pressureRate'] is not None and generated['pressureRate'] is not None
            split = available and all(p['noBlitzPressureRate'] is not None for p in (allowed,generated))
            four = available and all(p['fourOrFewerPressureRate'] is not None for p in (allowed,generated))
            if split:
                reason = (f"{names[d]} generated pressure on {generated['noBlitzPressureRate']:.1%} of charted "
                          f"dropbacks with no charted blitzer ({generated['noBlitzDropbacks']} plays); "
                          f"{names[o]} allowed it on {allowed['noBlitzPressureRate']:.1%} "
                          f"({allowed['noBlitzDropbacks']} plays). Different opponents; not a forecast of this matchup.")
            elif four:
                reason = (f"With four or fewer rushers, {names[d]} generated pressure on "
                          f"{generated['fourOrFewerPressureRate']:.1%} of charted dropbacks "
                          f"({generated['fourOrFewerDropbacks']} plays); {names[o]} allowed it on "
                          f"{allowed['fourOrFewerPressureRate']:.1%} ({allowed['fourOrFewerDropbacks']} plays). "
                          "This counts total rushers, not blitz calls. Different opponents; not a forecast.")
            elif available:
                reason = (f"{names[d]} generated pressure on {generated['pressureRate']:.1%} of charted "
                          f"dropbacks; {names[o]} allowed it on {allowed['pressureRate']:.1%}. "
                          "No-blitz samples or coverage did not clear the bar on both sides.")
            else:
                reason = "Charted pressure samples or coverage did not clear the bar on both sides."
            matchups.append({'offense': names[o], 'defense': names[d], 'allowed': allowed,
                             'generated': generated, 'reason': reason,
                             'observedAt': max(observations[pk]+observations[dk]).isoformat() if available else None,
                             'status': 'available' if split else 'partial' if available else 'unavailable'})
        levels = {m['status'] for m in matchups}
        status = next(iter(levels)) if len(levels)==1 else 'partial'
        return {'status': status, 'source': self.source, 'usedInForecast': False, 'matchups': matchups,
                'windowDays': WINDOW.days, 'sourceNotes': {'participation': PARTICIPATION,
                                                        'charting': CHARTING, 'availability': AVAILABILITY}}
