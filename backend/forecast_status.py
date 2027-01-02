"""Read-only owner diagnostics. Only explicit owner requests may include saved evaluations."""
from .providers import timestamp
from .shadow_cycle import WINDOW
from .validation import EVALUATED, PROTOCOL
from .web_research import matches_game

REASONS = {
    'schedule_market_conflict': 'The schedule and market records could not be matched uniquely.',
    'no_recent_spread_scan': 'No spread scan was available from the past 30 minutes.',
    'no_matching_spread_in_scan': 'The latest saved spread scan had no matching matchup.',
    'spread_scan_outside_window': 'The spread scan fell outside the 60–75 minute forecast window.',
    'spread_without_saved_brief': 'The scan listed a spread but no matching brief was saved.',
    'no_saved_brief': 'No matchup brief was saved in time.',
    'cutoff_window_missed': 'The pregame check missed its window.',
    'neutral_site_unverified': 'The home or neutral venue could not be confirmed.',
    'insufficient_verified_finals': 'There were too few verified results for these teams.',
    'no_current_cutoff_offer': 'No current spread was saved during the check.',
    'home_offer_missing': 'The home spread was missing.',
    'no_current_spread_pair': 'No book had a current spread for both teams.',
    'incomplete_three_book_pairs': 'Fewer than three books had qualifying spread pairs.',
    'nfl_shadow_forecast_unavailable': 'No verified NFL model forecast was saved for this game.',
    'matchup_stats_unavailable': 'Verified matchup statistics were unavailable.',
    'forecast_not_point_in_time': 'The forecast inputs missed the cutoff.',
}


def describe(db, game, now, *, include_review=False):
    league, event = game.get('league'), game.get('eventId')
    tip = timestamp(game.get('kickoff'))
    cutoff = timestamp(game.get('researchCutoff') or game.get('kickoff'))
    if (not event or league not in ('nba','ncaab','nfl') or not tip or not cutoff
            or not now < cutoff <= tip or game.get('sample') or game.get('scheduleChanged')
            or game.get('scheduleOnly') or game.get('publishPicks')):
        return None
    records = db.recent('agent-validation-'+league, event, 2)
    if records:
        item = records[0]
        row = item['data']
        at = timestamp(item['ingestedAt'])
        if (len(records) != 1 or not at or not at <= now or row.get('sample')
                or row.get('protocol') != PROTOCOL or not matches_game(row, game)
                or timestamp(row.get('registeredAt')) != at
                or row.get('originalDecisionKey') != game.get('decisionKey')):
            return None
        if row.get('status') in EVALUATED:
            if not WINDOW[0] <= cutoff-at <= WINDOW[1]:
                return None
            status = dict(state='recorded', recordedAt=at.isoformat())
            if include_review and not game.get('recommendationsEnabled'):
                try:
                    review = _review(db, row, at, now)
                except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError):
                    review = None
                if review:
                    status['review'] = dict(review, expiresAt=cutoff.isoformat())
            return status
        if row.get('status') == 'not_evaluated':
            return dict(state='skipped', reason=REASONS.get(row.get('reason'),
                        'The available evidence did not meet the forecast requirements.'))
        return None
    return dict(state='waiting', opensAt=(cutoff-WINDOW[1]).isoformat(),
                closesAt=(cutoff-WINDOW[0]).isoformat())


def _review(db, row, at, now):
    """Replay only the frozen pair. Never let a new price change the verdict."""
    from .briefing import break_even
    from .model_experiments import verified_comparison
    from .pregame_features import _pairs
    from .spread_shadow_mvp import TEST_MIN_EDGE, evaluate

    proof = verified_comparison(row, at)
    if (not proof or row.get('publishPicks') is not False
            or row.get('recommendationsEnabled') is not False):
        return None
    offer = proof['offer']
    captured = timestamp(offer['capturedAt'])
    book = offer['bookKey']
    pair = _pairs(row['offers'], row, captured).get(book)
    if not pair or any(q.get('sample') or q.get('league') != row['league'] for q in pair[:2]):
        return None
    home, away, _ = pair
    context = dict(league=row['league'], eventId=row['eventId'], homeLine=home['line'],
                   cutoff=(timestamp(row['kickoff'])-WINDOW[0]).isoformat(), modelVersion=row['modelVersion'])
    replay = evaluate(row['league'], dict(eventId=row['eventId'], kickoff=row['kickoff'],
                      quote=home, oppositeQuote=away, frozenAt=at.isoformat(),
                      modelContext=context, model=row['forecast']['model']))
    if (replay['status'] != row['status'] or row['evaluation']['status'] != row['status']
            or replay['evaluatedOffer'] != row['evaluation']['evaluatedOffer']
            or replay['modelPush'] != row['evaluation']['modelPush']):
        return None
    # Only report a change we actually observed. No current-price claim.
    changed = False
    latest = db.latest('odds', row['league']+':spreads') if db is not None else None
    seen = timestamp(latest['ingestedAt']) if latest else None
    if seen and captured < seen <= now and not latest['data'].get('sample'):
        newer = _pairs(latest['data'].get('quotes', []), row, seen).get(book)
        if newer:
            side = newer[0] if offer['selection'] == row['home'] else newer[1]
            changed = any(side[k] != offer[k] for k in ('line','odds'))
    return dict(verdict='lean' if row['status']=='test_lean' else 'pass',
                selection=offer['selection'], line=offer['line'], odds=offer['odds'],
                bookKey=book, capturedAt=offer['capturedAt'], changed=changed,
                cover=proof['primaryProbability'], market=proof['marketProbability'],
                push=replay['modelPush'], breakEven=break_even(offer['odds']), threshold=TEST_MIN_EDGE)


def lean_comparison(records):
    """Compare the exact same side on verified, decisive leans before pagination."""
    from collections import defaultdict
    groups = defaultdict(list)
    for row in records:
        if row['verdict'] != 'lean' or row['outcome'] not in ('cover', 'loss'):
            continue
        line = row['line']
        side = 'underdog' if line > 0 else 'favorite' if line < 0 else 'even'
        groups['all'].append(row)
        groups[side].append(row)
    result = {}
    for side, rows in groups.items():
        size = len(rows)
        def score(key):
            return sum((r[key] - int(r['outcome'] == 'cover')) ** 2 for r in rows) / size
        result[side] = dict(games=size, covers=sum(r['outcome'] == 'cover' for r in rows),
                            modelBrier=score('cover'), marketBrier=score('market'))
    return result


def history(rows, validated, grade_counts, now):
    """Only replay original predictions. Final scores come from report's audited grades."""
    from collections import Counter
    grades = {row['eventId']: offer for row, _, offer in validated}
    records = []
    unverified = 0
    skips = Counter()
    for event, item in rows.items():
        row = item['data']
        if row.get('status') not in EVALUATED:
            skips[REASONS.get(row.get('reason'), 'Other forecast requirements were not met.')] += 1
            continue
        at = timestamp(item['ingestedAt'])
        tip = timestamp(row['kickoff'])
        try:
            review = _review(None, row, at, now) if WINDOW[0] <= tip-at <= WINDOW[1] else None
        except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError):
            review = None
        if not review:
            unverified += 1
            continue
        grade = grades.get(event)
        record = {k:review[k] for k in ('selection','line','odds','bookKey','capturedAt','verdict','cover','market','push')}
        record.update(home=row['home'], away=row['away'], kickoff=row['kickoff'],
                      modelVersion=row['modelVersion'], outcome='unverified' if grade_counts[event] else 'pending')
        if grade:
            record.update(outcome=grade['settlement'], homeScore=grade['homeScore'], awayScore=grade['awayScore'])
        records.append(record)
    records.sort(key=lambda r: timestamp(r['kickoff']), reverse=True)
    counts = {kind:dict(Counter(r['outcome'] for r in records if r['verdict']==kind))
              for kind in ('lean','pass')}
    return dict(counts=counts, skipped=dict(skips), excluded=unverified, total=len(records),
                comparison=lean_comparison(records), recent=records[:50])
