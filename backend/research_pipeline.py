"""Auditable multi-step research pipeline. Reads saved evidence only."""
from .bankroll import calibrated_probability, correlated_warnings, load_settings, size_bet
from .market_analysis import analyze_market
from .matchup_depth import factor_tags, matchup_depth
from .providers import timestamp
from .thesis import build_thesis, research_stance

TRACE = 'agent-research-trace'


def run_pipeline(db, row, now, *, persist=False, slate_rows=None, champion=None, performance=None):
    history = db.event_odds_history(row['league'], row['eventId']) if db is not None else []
    cutoff = timestamp(row.get('savedAt')) or now
    market = analyze_market(
        history, league=row['league'], event_id=row['eventId'], kickoff=row['kickoff'],
        home=row['home'], away=row['away'], selection=row['home'], cutoff=cutoff)
    current_market = analyze_market(
        history, league=row['league'], event_id=row['eventId'], kickoff=row['kickoff'],
        home=row['home'], away=row['away'], selection=row['home'], cutoff=now)
    depth = matchup_depth(row, db, now)
    stance = research_stance(row, market, depth, row.get('shadow'), champion)
    thesis = build_thesis(row, market, depth, stance)
    settings = load_settings(db) if db is not None else None
    probability, calibrated = calibrated_probability(row.get('shadow'), performance)
    warnings = correlated_warnings(row, slate_rows or [])
    sizing = size_bet(row.get('featuredOffer') or (row.get('offers') or [None])[0],
                      probability, settings, calibrated=calibrated, correlated=warnings)
    steps = [
        _step('market', 'Market and line-movement analysis', market.get('state') == 'observed', market),
        _step('matchup', 'Sport-specific matchup depth', depth.get('verifiedCount', 0) > 0, depth),
        _step('thesis', 'Bull vs bear thesis and invalidation triggers', True, {
            'stance': thesis['stance'], 'bull': thesis['bull'], 'bear': thesis['bear'],
            'devilsAdvocate': thesis['devilsAdvocate'],
            'invalidationTriggers': thesis['invalidationTriggers'],
        }),
        _step('sizing', 'Bankroll and fractional-Kelly discipline', True, sizing),
    ]
    trace = {
        'decisionKey': row.get('decisionKey'),
        'eventId': row.get('eventId'),
        'league': row.get('league'),
        'generatedAt': now.isoformat(),
        'steps': steps,
        'market': market,
        'currentMarket': current_market,
        'matchup': depth,
        'factorTags': factor_tags(depth),
        'stance': stance,
        'thesis': thesis,
        'sizing': sizing,
        'publishPicks': False,
        'recommendationsEnabled': False,
    }
    if persist and db is not None:
        db.save(TRACE, row['league'], {
            'decisionKey': row.get('decisionKey'), 'eventId': row.get('eventId'),
            'trace': trace, 'savedAt': now.isoformat(),
        }, now)
    return trace


def latest_trace(db, league, decision_key):
    for item in db.recent(TRACE, league, 1024):
        if item['data'].get('decisionKey') == decision_key:
            return item['data'].get('trace')
    return None


def _step(step_id, title, complete, payload):
    return {
        'id': step_id, 'title': title,
        'status': 'complete' if complete else 'incomplete',
        'payload': payload,
    }
