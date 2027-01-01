"""Build and use a fixed prior-season NFL benchmark. No network or fitting at game time."""
from collections import Counter
from datetime import timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from .model_experiments import digest, fingerprint, freeze
from .nfl_margin import MarginModel, MIN_GAMES, VERSION, training
from .nfl_margin_shadow import exact_pairs, forecasts, WINDOW
from .nfl_matchup_stats import SOURCE, SCHEDULE, ET
from .nfl_signals import PROVIDER
from .pregame_features import same_game
from .providers import timestamp
from .spread_shadow_mvp import evaluate

EXPECTED = '4abdbb6d93dfa0103f2c4b30512b7a93278993a073cb7dcf063c1c632e103342'
FILE = Path(__file__).with_name('nfl_prior.json')
SEASONS = (2021, 2022, 2023, 2024, 2025)


def build(paths):
    rows = [r for r in training(paths) if r['season'] in SEASONS]
    counts = Counter(r['season'] for r in rows)
    if set(counts) != set(SEASONS) or len(rows) < MIN_GAMES:
        raise ValueError('Incomplete training seasons')
    model = MarginModel(rows)
    return dict(version=VERSION, games=len(rows), seasons=sorted(counts), weights=model.weights,
                trainingHash=digest(rows), sources=[sha256(p.read_bytes()).hexdigest() for p in paths],
                cases=[[a,m,n] for (a,m),n in model.cases.items()])


@lru_cache(maxsize=1)
def fitted():
    data = json.loads(FILE.read_text())
    if (digest(data) != EXPECTED or data['version'] != VERSION or tuple(data['seasons']) != SEASONS
            or data['games'] < MIN_GAMES or sum(c[2] for c in data['cases']) != data['games']):
        raise ValueError('Prior-season model mismatch')
    model = MarginModel.from_summary(data['weights'], data['cases'])
    return model, data


def register(reader, row, now):
    """Use an exact previously observed matchup, then freeze with the current offer."""
    tip, captured = timestamp(row['kickoff']), timestamp(row['savedAt'])
    if not tip or not captured or not WINDOW[0] <= tip-now <= tip-captured <= WINDOW[1]:
        return None
    day = tip.astimezone(ET).date()
    if day.year - int(day.month < 3) != SEASONS[-1]+1:
        return None
    items = reader.asof(PROVIDER, day.isoformat(), captured)
    if not items:
        return None
    item = items[0]
    matches = [r for r in item['data']['rows'] if same_game(r,row)]
    if len(matches) != 1:
        return None
    stats = matches[0]['nflMatchupStats']
    observed = timestamp(stats['observedAt'])
    if (stats.get('source') != SOURCE or stats.get('scheduleSource') != SCHEDULE
            or not observed or not captured-timedelta(days=7) <= observed <= timestamp(item['ingestedAt'])
            or any(q.get('sample') or q.get('league')!='nfl' for q in row['offers'])):
        return None
    pairs = exact_pairs(row,captured)
    if len(pairs) < 3 or any(now-timestamp(q['providerUpdatedAt']) > timedelta(minutes=15)
                             for pair in pairs.values() for q in pair):
        return None
    model, data = fitted()
    # Registration itself is the immutable capture. The stats receipt predates the quote.
    result = forecasts(row['quoteSnapshotId'], now, [dict(row,nflMatchupStats=stats)], model, now)
    if not result:
        return None
    forecast, identity = result[0], fingerprint('nfl', VERSION, EXPECTED)
    verdict = evaluate('nfl',forecast)
    comparison = freeze('nfl',row['eventId'],row['kickoff'],next(iter(pairs.values())),
                        verdict,forecast['modelVariants'],identity,now)
    if not comparison:
        return None
    return dict(status=verdict['status'],reason=verdict.get('reason'),forecast=forecast,
                evaluation=verdict,modelVersion=VERSION,modelFingerprint=identity,
                modelComparison=comparison,publishPicks=False,
                historyEvidence=dict(trainingHash=data['trainingHash'],modelDigest=EXPECTED,
                                     historyGames=data['games'],trainingLastSeason=SEASONS[-1],
                                     statsSnapshotId=item['snapshotId'],sourceCaptureId=row['quoteSnapshotId']))


if __name__ == '__main__':
    import sys
    payload = build([Path(p) for p in sys.argv[1:]])
    print(digest(payload), file=sys.stderr)
    print(json.dumps(payload,separators=(',',':'),allow_nan=False))
