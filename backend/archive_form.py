"""Owner-only descriptive summaries. Never combine scores from different feeds."""
from collections import Counter, defaultdict
from datetime import timedelta

from .providers import timestamp
from .schedule_feed import ET, normalize
from .season_archive import FILES, supplement
from .team_history import MAX_TEAM_ROWS, season_for, valid_result


def index(db, league, now):
    if league not in FILES:
        return {}
    games = []
    # Read the pinned snapshot once per league, independent of the slate size.
    try:
        supplement(db, league, now, 366, games)
    except (KeyError, ValueError, AttributeError, TypeError):
        return {}
    if not games:
        return {}
    by_team = defaultdict(list)
    names = defaultdict(set)
    appearances = Counter()
    for row in games:
        if not valid_result(row, league, 2026, now):
            continue
        tip = timestamp(row['kickoff'])
        for side, other in (('home', 'away'), ('away', 'home')):
            key = normalize(row[side])
            names[key].add(row[side])
            appearances[key, tip.astimezone(ET).date()] += 1
            by_team[key].append(dict(eventId=row['eventId'], kickoff=tip.isoformat(),
                                     opponent=row[other], points=row[side+'Score'],
                                     allowed=row[other+'Score']))
    # Exclude ambiguous names and conflicting same-day appearances.
    ambiguous = {key for (key, _), count in appearances.items() if count > 1}
    teams = {key: sorted(rows, key=lambda r:r['kickoff'], reverse=True)
             for key, rows in by_team.items() if len(names[key]) == 1 and key not in ambiguous}
    return dict(league=league, observedAt=games[0]['resultObservedAt'], teams=teams)


def project(game, form, now, *, detail=False):
    if (not form or game.get('sample') or game.get('scheduleChanged')
            or game.get('league') != form.get('league')):
        return
    tip = timestamp(game.get('kickoff'))
    observed = timestamp(form.get('observedAt'))
    if not tip or not observed or not observed < now < tip or season_for(game['league'], tip) != 2026:
        return
    teams = {}
    for side in ('away','home'):
        name = game.get(side)
        if not isinstance(name,str) or not name.strip():
            return
        rows = form['teams'].get(normalize(name), [])
        if len(rows) < 5:
            return
        teams[side] = dict(name=name, totalSaved=len(rows), games=rows[:MAX_TEAM_ROWS])
    if normalize(game['away']) == normalize(game['home']):
        return
    if detail:
        code, _, revision, _ = FILES[game['league']]
        game['archiveHistory'] = dict(state='available', season=2026, coverageComplete=False,
            source='hoopR · ESPN', observedAt=observed.isoformat(), teams=teams,
            sourceUrl=f'https://github.com/sportsdataverse/hoopR-{code}-data/tree/{revision}/{code}/schedules/parquet')
    if game.get('scheduleOnly') or now - observed > timedelta(days=7):
        return
    summary = {}
    for side, team in teams.items():
        rows = team['games'][:5]
        if now - timestamp(rows[0]['kickoff']) > timedelta(days=21):
            return
        summary[side] = dict(wins=sum(r['points'] > r['allowed'] for r in rows),
                             through=rows[0]['kickoff'])
    game['archiveForm'] = summary
