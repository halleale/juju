"""Read-only owner diagnostics. Never return a side, price or model score."""
from .providers import timestamp
from .shadow_cycle import WINDOW
from .validation import EVALUATED, PROTOCOL
from .web_research import matches_game

REASONS = {
    'no_saved_brief': 'No matchup brief was saved in time.',
    'cutoff_window_missed': 'The pregame check missed its window.',
    'neutral_site_unverified': 'The home or neutral venue could not be confirmed.',
    'insufficient_verified_finals': 'There were too few verified results for these teams.',
    'no_current_cutoff_offer': 'No current spread was saved during the check.',
    'home_offer_missing': 'The home spread was missing.',
    'no_current_spread_pair': 'No book had a current spread for both teams.',
    'incomplete_three_book_pairs': 'Fewer than three books had qualifying spread pairs.',
    'matchup_stats_unavailable': 'Verified matchup statistics were unavailable.',
    'forecast_not_point_in_time': 'The forecast inputs missed the cutoff.',
}


def describe(db, game, now):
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
            return dict(state='recorded', recordedAt=at.isoformat())
        if row.get('status') == 'not_evaluated':
            return dict(state='skipped', reason=REASONS.get(row.get('reason'),
                        'The available evidence did not meet the forecast requirements.'))
        return None
    return dict(state='waiting', opensAt=(cutoff-WINDOW[1]).isoformat(),
                closesAt=(cutoff-WINDOW[0]).isoformat())
