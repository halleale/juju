"""Durable post-mortem lessons. Process error is separated from variance."""
from .providers import timestamp

LESSON = 'agent-lesson'


def classify_grade(decision, settlement):
    offers = settlement.get('offers') or []
    lost = [o for o in offers if o.get('settlement') == 'loss']
    covered = [o for o in offers if o.get('settlement') == 'cover']
    clv_values = [o['clv']['clv'] for o in offers if isinstance(o.get('clv'), dict) and o['clv'].get('clv') is not None]
    mean_clv = sum(clv_values) / len(clv_values) if clv_values else None
    gaps = decision.get('gaps') or []
    missing_availability = any('availability' in g.lower() or 'player status' in g.lower() for g in gaps)
    next_open = (decision.get('nextCheck') or {}).get('status') == 'open'
    if lost and missing_availability:
        return _lesson(decision, 'process_error', 'missed_injury',
                       'A graded loss landed on a decision that still lacked verified availability.',
                       mean_clv)
    if lost and mean_clv is not None and mean_clv < 0:
        return _lesson(decision, 'process_error', 'negative_clv',
                       'The frozen offer lost closing-line value. Review whether the saved price was already stale.',
                       mean_clv)
    if lost and next_open:
        return _lesson(decision, 'process_error', 'unresolved_follow_up',
                       'A follow-up was still open at grading. Unresolved official questions are process gaps.',
                       mean_clv)
    if lost and mean_clv is not None and mean_clv >= 0:
        return _lesson(decision, 'variance', 'sound_process_bad_outcome',
                       'CLV was non-negative and coverage was intact. The loss is recorded as variance, not a weight change.',
                       mean_clv)
    if covered and mean_clv is not None and mean_clv < 0:
        return _lesson(decision, 'process_error', 'chased_bad_line',
                       'The side covered, but the frozen price lost to the close. Process still needs a line review.',
                       mean_clv)
    if lost:
        return _lesson(decision, 'variance', 'ungraded_clv_loss',
                       'The offer lost and no verified near-close CLV was available. Missing CLV is not treated as a process conviction.',
                       mean_clv)
    return None


def record_lessons(db, now, days=14):
    written = []
    existing = set()
    for league in ('nfl', 'nba', 'ncaab'):
        for item in db.recent(LESSON, league, 2048):
            existing.add((item['data'].get('decisionKey'), item['data'].get('subtype')))
        decisions = {item['data']['decisionKey']: item['data'] for item in db.recent('agent-decision', league, 2048)}
        for item in db.recent('agent-settlement', league, 2048):
            when = timestamp(item['ingestedAt'])
            if not when or (now - when).days > days:
                continue
            decision = decisions.get(item['data'].get('decisionKey'))
            if not decision:
                continue
            lesson = classify_grade(decision, item['data'])
            if not lesson:
                continue
            key = (lesson['decisionKey'], lesson['subtype'])
            if key in existing:
                continue
            db.save(LESSON, league, lesson, now)
            existing.add(key)
            written.append(lesson)
    return written


def recent_lessons(db, limit=40):
    rows = []
    for league in ('nfl', 'nba', 'ncaab'):
        for item in db.recent(LESSON, league, limit):
            rows.append(item['data'])
    rows.sort(key=lambda r: r.get('recordedAt') or '', reverse=True)
    return rows[:limit]


def lessons_for_spot(db, row, tags=None, limit=5):
    tags = set(tags or [])
    league = row.get('league')
    matches = []
    for lesson in recent_lessons(db, 80):
        if lesson.get('league') != league:
            continue
        lesson_tags = set(lesson.get('factorTags') or [])
        if tags and lesson_tags and not (tags & lesson_tags):
            continue
        matches.append(lesson)
        if len(matches) >= limit:
            break
    return matches


def _lesson(decision, classification, subtype, text, mean_clv):
    tags = []
    if decision.get('researchStatus') == 'market_only' or decision.get('gaps'):
        tags.append('missing_availability')
    if any(e.get('kind') == 'rest' for e in decision.get('evidence') or []):
        tags.append('nba_back_to_back')
    if decision.get('league') == 'nfl':
        tags.append('nfl_injuries')
    return {
        'decisionKey': decision.get('decisionKey'),
        'eventId': decision.get('eventId'),
        'league': decision.get('league'),
        'home': decision.get('home'),
        'away': decision.get('away'),
        'classification': classification,
        'subtype': subtype,
        'lesson': text,
        'meanClv': mean_clv,
        'factorTags': tags,
        'recordedAt': decision.get('savedAt'),
        'recommendationsEnabled': False,
    }
