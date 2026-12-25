"""Weekly miss review. Writes versioned proposals; never mutates production weights."""
from collections import Counter
from datetime import timedelta

from .providers import timestamp

POSTMORTEM = 'agent-postmortem'
PROPOSAL = 'agent-change-proposal'
PROMPT_VERSION = 'juju-reason-v1'


def weekly_postmortem(db, now, days=7):
    misses = []
    patterns = Counter()
    for league in ('nfl', 'nba', 'ncaab'):
        decisions = {item['data']['decisionKey']: item['data'] for item in db.recent('agent-decision', league, 2048)}
        for item in db.recent('agent-settlement', league, 2048):
            when = timestamp(item['ingestedAt'])
            if not when or now - when > timedelta(days=days):
                continue
            decision = decisions.get(item['data'].get('decisionKey'))
            if not decision:
                continue
            lost = [o for o in item['data'].get('offers', []) if o.get('settlement') == 'loss']
            if not lost:
                continue
            gaps = decision.get('gaps') or []
            next_check = (decision.get('nextCheck') or {}).get('kind')
            clv_neg = any(isinstance(o.get('clv'), dict) and (o['clv'].get('clv') or 0) < 0 for o in lost)
            reason = ('missing_availability' if any('no verified player status' in g.lower() or 'availability' in g.lower()
                                                    for g in gaps) else
                      'negative_clv' if clv_neg else
                      'unresolved_follow_up' if next_check else 'model_or_market_miss')
            patterns[f'{league}:{reason}'] += 1
            misses.append({
                'league': league, 'decisionKey': decision['decisionKey'], 'eventId': decision['eventId'],
                'home': decision['home'], 'away': decision['away'], 'reason': reason,
                'lostOffers': len(lost), 'gaps': gaps, 'nextCheck': next_check,
            })
    report = {
        'generatedAt': now.isoformat(), 'windowDays': days, 'misses': misses,
        'patterns': dict(patterns), 'recommendationsEnabled': False,
        'note': 'This review inspects graded misses. It does not change live weights or publish picks.',
    }
    db.save(POSTMORTEM, now.date().isoformat(), report, now)
    proposal = _proposal(report, now)
    db.save(PROPOSAL, proposal['version'], proposal, now)
    return {'postmortem': report, 'proposal': proposal}


def latest_postmortem(db):
    item = db.latest(POSTMORTEM)
    return item['data'] if item else None


def latest_proposal(db):
    item = db.latest(PROPOSAL)
    return item['data'] if item else None


def _proposal(report, now):
    top = sorted(report['patterns'].items(), key=lambda kv: -kv[1])[:5]
    version = f"proposal-{now.strftime('%Y%m%d')}-{PROMPT_VERSION}"
    changes = []
    for key, count in top:
        league, reason = key.split(':', 1)
        changes.append({
            'league': league, 'pattern': reason, 'count': count,
            'proposal': _text(reason),
            'appliesTo': 'research_checklist' if reason != 'model_or_market_miss' else 'shadow_model_review',
        })
    if not changes:
        changes.append({'league': 'all', 'pattern': 'no_graded_misses', 'count': 0,
                        'proposal': 'No graded misses in the window. Keep current research gates.',
                        'appliesTo': 'none'})
    return {
        'version': version, 'createdAt': now.isoformat(), 'status': 'proposed',
        'autoApplied': False, 'promptVersion': PROMPT_VERSION,
        'changes': changes,
        'note': 'Human review is required before any model weight or prompt change is promoted.',
    }


def _text(reason):
    return {
        'missing_availability': 'Require official availability coverage before a matchup is treated as researched.',
        'negative_clv': 'Review whether frozen offers were stale relative to the near-close market.',
        'unresolved_follow_up': 'Resolve open next_check items from official sources before the pregame cutoff.',
        'model_or_market_miss': 'Keep shadow forecasts unpublished and inspect feature coverage on the missed cohort.',
    }.get(reason, 'Inspect the miss cohort without changing production weights.')
