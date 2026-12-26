"""Champion vs shadow challenger lifecycle and segmented research diagnostics."""
from collections import defaultdict

from .bankroll import load_settings
from .lessons import recent_lessons
from .performance import all_performance
from .providers import timestamp
from .thesis import research_stance

CHAMPION = 'agent-champion'
CHALLENGER = 'agent-challenger'
EVAL = 'agent-challenger-eval'
PROMOTE = 'agent-champion-promotion'
MIN_SAMPLES = 30

DEFAULT_CHAMPION = {
    'version': 'champion-v1',
    'passThreshold': 0.02,
    'requireSourced': True,
    'status': 'live',
}
DEFAULT_CHALLENGER = {
    'version': 'challenger-pass-025',
    'parent': 'champion-v1',
    'passThreshold': 0.025,
    'requireSourced': True,
    'status': 'shadow',
    'note': 'Shadow challenger raises the unpublished pass threshold. It never auto-promotes.',
}


def ensure_lifecycle(db, now):
    if not db.latest(CHAMPION):
        db.save(CHAMPION, 'live', {**DEFAULT_CHAMPION, 'promotedAt': now.isoformat()}, now)
    if not db.latest(CHALLENGER):
        db.save(CHALLENGER, DEFAULT_CHALLENGER['version'], {**DEFAULT_CHALLENGER, 'createdAt': now.isoformat()}, now)
    return current_champion(db), current_challenger(db)


def current_champion(db):
    item = db.latest(CHAMPION)
    return item['data'] if item else dict(DEFAULT_CHAMPION)


def current_challenger(db):
    item = db.latest(CHALLENGER)
    return item['data'] if item else dict(DEFAULT_CHALLENGER)


def evaluate_slate(db, rows, now):
    champion, challenger = ensure_lifecycle(db, now)
    comparisons = []
    for row in rows:
        market = (row.get('researchTrace') or {}).get('market') or {'state': 'missing'}
        depth = (row.get('researchTrace') or {}).get('matchup') or {'coverage': 'market_only', 'missingCount': 3}
        champ = research_stance(row, market, depth, row.get('shadow'), champion)
        chall = research_stance(row, market, depth, row.get('shadow'), challenger)
        comparisons.append({
            'decisionKey': row.get('decisionKey'), 'eventId': row.get('eventId'),
            'league': row.get('league'), 'champion': champ['label'], 'challenger': chall['label'],
            'agree': champ['label'] == chall['label'],
        })
    record = {
        'evaluatedAt': now.isoformat(), 'champion': champion['version'],
        'challenger': challenger['version'], 'comparisons': comparisons,
        'disagreements': sum(1 for c in comparisons if not c['agree']),
        'recommendationsEnabled': False,
    }
    db.save(EVAL, now.date().isoformat(), record, now)
    return record


def head_to_head(db, now, days=28):
    # Diagnostics must not initialize models during a read-only GET.
    champion, challenger = current_champion(db), current_challenger(db)
    champ_stats = _version_stats(db, champion, now, days)
    chall_stats = _version_stats(db, challenger, now, days)
    return {
        'champion': {**champion, **champ_stats},
        'challenger': {**challenger, **chall_stats},
        'minSamples': MIN_SAMPLES,
        'promotionEligible': False,
        'promotionReason': 'Independent prospective model comparison is not yet established.',
        'recommendationsEnabled': False,
    }


def promote(db, challenger_version, now, confirm=False):
    if not confirm:
        return {'ok': False, 'reason': 'confirmation_required', 'recommendationsEnabled': False}
    champion, challenger = ensure_lifecycle(db, now)
    if challenger.get('version') != challenger_version:
        return {'ok': False, 'reason': 'unknown_challenger', 'recommendationsEnabled': False}
    board = head_to_head(db, now)
    if not board['promotionEligible']:
        return {'ok': False, 'reason': 'sample_or_metric_guard', 'headToHead': board,
                'recommendationsEnabled': False}
    previous = champion
    promoted = {
        'version': challenger['version'],
        'passThreshold': challenger['passThreshold'],
        'requireSourced': challenger.get('requireSourced', True),
        'status': 'live',
        'promotedAt': now.isoformat(),
        'previousVersion': previous.get('version'),
    }
    db.save(CHAMPION, 'live', promoted, now)
    db.save(PROMOTE, promoted['version'], {
        'action': 'promote', 'from': previous, 'to': promoted, 'at': now.isoformat(),
        'headToHead': board, 'autoApplied': False,
    }, now)
    next_challenger = {
        **DEFAULT_CHALLENGER,
        'version': f"challenger-after-{promoted['version']}",
        'parent': promoted['version'],
        'passThreshold': round(float(promoted['passThreshold']) + 0.005, 3),
        'createdAt': now.isoformat(),
    }
    db.save(CHALLENGER, next_challenger['version'], next_challenger, now)
    return {'ok': True, 'champion': promoted, 'previous': previous, 'recommendationsEnabled': False}


def rollback(db, now, confirm=False):
    if not confirm:
        return {'ok': False, 'reason': 'confirmation_required', 'recommendationsEnabled': False}
    history = db.recent(CHAMPION, 'live', 20)
    if len(history) < 2:
        return {'ok': False, 'reason': 'no_prior_champion', 'recommendationsEnabled': False}
    current = history[0]['data']
    prior = history[1]['data']
    restored = {**prior, 'status': 'live', 'rolledBackAt': now.isoformat(),
                'rolledBackFrom': current.get('version')}
    db.save(CHAMPION, 'live', restored, now)
    db.save(PROMOTE, restored['version'], {
        'action': 'rollback', 'from': current, 'to': restored, 'at': now.isoformat(),
        'autoApplied': False,
    }, now)
    return {'ok': True, 'champion': restored, 'previous': current, 'recommendationsEnabled': False}


def segmented_performance(db, now):
    base = all_performance(db, now)
    settings = load_settings(db)
    champion = current_champion(db)
    segments = {}
    for league, stats in base.items():
        grades = _grades(db, league, now)
        segments[league] = {
            **stats,
            'roi': _roi(grades, champion, settings),
            'byMarket': _bucket(grades, lambda g: g.get('market') or 'spreads'),
            'byEdgeBucket': _edge_buckets(grades),
            'byResearchFactor': _factor_buckets(grades),
            'winRate': stats.get('coverRateExcludingPush'),
        }
    return segments


def learning_payload(db, now):
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'segments': segmented_performance(db, now),
        'headToHead': head_to_head(db, now),
        'lessons': recent_lessons(db),
        'promotions': _promotions(db),
    }


def _promotions(db):
    rows = []
    seen = set()
    versions = {current_champion(db).get('version'), current_challenger(db).get('version'),
                current_champion(db).get('previousVersion'), 'champion-v1', 'challenger-pass-025'}
    for version in versions:
        if not version:
            continue
        for item in db.recent(PROMOTE, version, 20):
            key = (item['ingestedAt'], item['data'].get('action'), item['data'].get('at'))
            if key in seen:
                continue
            seen.add(key)
            rows.append(item['data'])
    rows.sort(key=lambda r: r.get('at') or '', reverse=True)
    return rows[:20]


def _version_stats(db, version, now, days):
    samples = []
    for league in ('nfl', 'nba', 'ncaab'):
        samples.extend(_grades(db, league, now, days))
    plays = []
    brier_terms = []
    clv_terms = []
    for grade in samples:
        stance = research_stance(grade['decision'],
                                 (grade['decision'].get('researchTrace') or {}).get('market') or {'state': 'observed'},
                                 (grade['decision'].get('researchTrace') or {}).get('matchup') or {'coverage': 'partial', 'missingCount': 0},
                                 grade['decision'].get('shadow'), version)
        if stance['label'] != 'PLAY':
            continue
        home = next((o for o in grade.get('offers', []) if o.get('selection') == grade['decision']['home']), None)
        if not home:
            continue
        plays.append(home)
        if isinstance(home.get('clv'), dict) and home['clv'].get('clv') is not None:
            clv_terms.append(home['clv']['clv'])
        model = ((grade['decision'].get('shadow') or {}).get('forecast') or {}).get('model') or {}
        if home.get('settlement') in {'cover', 'loss'} and isinstance(model.get('cover'), (int, float)):
            outcome = 1.0 if home['settlement'] == 'cover' else 0.0
            brier_terms.append((model['cover'] - outcome) ** 2)
    decided = [o for o in plays if o.get('settlement') in {'cover', 'loss'}]
    wins = sum(o['settlement'] == 'cover' for o in decided)
    return {
        'samples': len(samples),
        'plays': len(plays),
        'winRate': (wins / len(decided)) if decided else None,
        'meanClv': (sum(clv_terms) / len(clv_terms)) if clv_terms else None,
        'brier': (sum(brier_terms) / len(brier_terms)) if brier_terms else None,
        'roi': _roi_from_offers(plays),
    }


def _eligible(champ, chall):
    if champ['samples'] < MIN_SAMPLES or chall['samples'] < MIN_SAMPLES:
        return False
    if chall['plays'] < 10:
        return False
    if chall.get('meanClv') is None or champ.get('meanClv') is None:
        return False
    if chall['meanClv'] <= champ['meanClv']:
        return False
    if chall.get('brier') is not None and champ.get('brier') is not None and chall['brier'] > champ['brier']:
        return False
    if chall.get('roi') is not None and champ.get('roi') is not None and chall['roi'] < champ['roi']:
        return False
    return True


def _grades(db, league, now, days=28):
    decisions = {item['data']['decisionKey']: item['data'] for item in db.recent('agent-decision', league, 2048)}
    grades = []
    for item in db.recent('agent-settlement', league, 2048):
        when = timestamp(item['ingestedAt'])
        if not when or (now - when).days > days:
            continue
        decision = decisions.get(item['data'].get('decisionKey'))
        if decision:
            grades.append({**item['data'], 'decision': decision, 'market': 'spreads'})
    return grades


def _roi(grades, champion, settings):
    offers = []
    for grade in grades:
        stance = research_stance(grade['decision'],
                                 (grade['decision'].get('researchTrace') or {}).get('market') or {'state': 'observed'},
                                 (grade['decision'].get('researchTrace') or {}).get('matchup') or {'coverage': 'partial', 'missingCount': 0},
                                 grade['decision'].get('shadow'), champion)
        if stance['label'] == 'PLAY':
            offers.extend(grade.get('offers') or [])
    return _roi_from_offers(offers)


def _roi_from_offers(offers):
    pnl = 0.0
    n = 0
    for offer in offers:
        if offer.get('settlement') not in {'cover', 'loss', 'push'} or type(offer.get('odds')) is not int:
            continue
        n += 1
        if offer['settlement'] == 'push':
            continue
        if offer['settlement'] == 'cover':
            pnl += (100 / abs(offer['odds'])) if offer['odds'] < 0 else (offer['odds'] / 100)
        else:
            pnl -= 1
    return (pnl / n) if n else None


def _bucket(grades, key_fn):
    buckets = defaultdict(lambda: {'covers': 0, 'losses': 0, 'pushes': 0, 'n': 0})
    labels = {'cover': 'covers', 'loss': 'losses', 'push': 'pushes'}
    for grade in grades:
        key = key_fn(grade)
        for offer in grade.get('offers') or []:
            if offer.get('settlement') in labels:
                buckets[key][labels[offer['settlement']]] += 1
                buckets[key]['n'] += 1
    return dict(buckets)


def _edge_buckets(grades):
    buckets = {'no_edge': 0, 'thin': 0, 'cleared': 0}
    for grade in grades:
        edge = (((grade['decision'].get('shadow') or {}).get('evaluation') or {}).get('edge'))
        if not isinstance(edge, (int, float)):
            buckets['no_edge'] += 1
        elif edge < 0.02:
            buckets['thin'] += 1
        else:
            buckets['cleared'] += 1
    return buckets


def _factor_buckets(grades):
    buckets = defaultdict(int)
    for grade in grades:
        tags = (grade['decision'].get('researchTrace') or {}).get('factorTags') or []
        if not tags:
            buckets['untagged'] += 1
        for tag in tags:
            buckets[tag] += 1
    return dict(buckets)
