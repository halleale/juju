"""Labeled offline sample research used when live odds are not configured."""
from datetime import timedelta
import os

from .agent_writeup import narrative
from .next_check import next_check
from .reasoning import brief as grounded_brief
from .research_pipeline import run_pipeline
from .store import utcnow

SAMPLE_SOURCE = 'https://juju.local/sample-offline'
LEAGUES = (
    ('nfl', 'Sample Coast', 'Sample Prairie', -3.5, -110),
    ('nba', 'Sample Lakes', 'Sample Pines', -4.5, -108),
    ('ncaab', 'Sample State', 'Sample Tech', -2.5, -112),
)


def sample_data_enabled():
    flag = os.getenv('JUJU_SAMPLE_DATA', '').strip()
    if flag == '0':
        return False
    if flag == '1':
        return True
    published = bool(os.getenv('CURSOR_APP_ID', '').strip())
    return published and not os.getenv('ODDS_API_KEY', '').strip()


def live_snapshot_present(db):
    for league, *_ in LEAGUES:
        snap = db.latest('odds', f'{league}:spreads')
        if snap and not (snap.get('data') or {}).get('sample'):
            return True
    return False


def ensure_sample_data(db, now=None):
    """Seed labeled sample rows when the store has no live snapshots."""
    if not sample_data_enabled() or live_snapshot_present(db):
        return False
    now = now or utcnow()
    if db.latest('agent-decision', 'nfl') and (db.latest('odds', 'nfl:spreads') or {}).get('data', {}).get('sample'):
        return False
    kickoff = (now + timedelta(hours=3)).replace(microsecond=0)
    for league, away, home, line, odds in LEAGUES:
        event_id = f'sample-{league}'
        quotes = []
        for selection, signed in ((home, line), (away, -line)):
            quotes.append({
                'eventId': event_id, 'home': home, 'away': away, 'league': league,
                'kickoff': kickoff.isoformat(), 'market': 'Spread', 'bookKey': 'samplebook',
                'selection': selection, 'line': signed, 'odds': odds if selection == home else -110,
                'providerUpdatedAt': now.isoformat(), 'timestampScope': 'market',
                'capturedAt': now.isoformat(),
            })
        db.save('odds', f'{league}:spreads', {
            'quotes': quotes, 'sample': True, 'sourceUrl': SAMPLE_SOURCE,
            'note': 'Offline sample quotes. Not a live sportsbook offer.',
        }, now)
        offers = [{k: q[k] for k in (
            'eventId', 'kickoff', 'home', 'away', 'bookKey', 'selection', 'line', 'odds',
            'providerUpdatedAt', 'capturedAt')} for q in quotes]
        row = {
            'decisionKey': f'sample:{event_id}', 'eventId': event_id, 'league': league,
            'home': home, 'away': away, 'kickoff': kickoff.isoformat(),
            'savedAt': now.isoformat(), 'sourceUrl': SAMPLE_SOURCE, 'verdict': 'research',
            'coverProbability': None, 'officialTip': None, 'researchCutoff': kickoff.isoformat(),
            'moves': [], 'evidence': [], 'sample': True,
            'gaps': [
                'Sample offline row. Live odds and injury reports are not configured.',
                'No validated cover probability; no betting recommendation.',
            ],
            'offers': offers,
        }
        row['nextCheck'] = next_check(row)
        row['writeup'] = narrative(row)
        row['reasoning'] = grounded_brief(row)
        row['researchTrace'] = run_pipeline(db, row, now, persist=False)
        row['researchStance'] = row['researchTrace']['stance']
        db.save('agent-decision', league, row, now)
        db.save('agent-feed', 'alerts', {
            'kind': 'sample', 'league': league, 'eventId': event_id, 'home': home, 'away': away,
            'detail': 'Sample offline research is loaded because live odds are not configured.',
            'generatedAt': now.isoformat(),
        }, now)
    db.save('scheduler-receipt', 'worker', {
        'status': 'sample', 'mode': 'sample_offline', 'recommendationsEnabled': False,
        'finishedAt': now.isoformat(),
        'detail': 'Hosted worker is idle on sample data until ODDS_API_KEY is configured.',
    }, now)
    return True
