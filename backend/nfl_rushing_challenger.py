"""Research-only NFL challenger: opponent-adjusted rushing EPA given market/passing."""
import argparse
import csv
import json
from math import log
from random import Random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .briefing import break_even
from .spread_replay import clip, forecast, metrics, number

TEST_START, TEST_END = 2022, 2025
MIN_TRAIN = 500
LAG = timedelta(days=2)


def team_stats(files):
    by_game = defaultdict(dict)
    for p in files:
        with p.open(newline='', encoding='utf-8') as file:
            for row in csv.DictReader(file):
                if row['season_type'] != 'REG':
                    continue
                game, team, opponent = (row[k] for k in ('game_id', 'team', 'opponent_team'))
                epa, attempts, sacks = (number(row[k]) for k in ('passing_epa', 'attempts', 'sacks_suffered'))
                if any(x is None for x in (epa, attempts, sacks)) or attempts + sacks < 10:
                    continue
                rush_epa, carries = (number(row[k]) for k in ('rushing_epa','carries'))
                if rush_epa is None or carries is None or carries < 10:
                    continue
                if team in by_game[game]:
                    raise ValueError(f'Duplicate team stats {game} {team}')
                by_game[game][team] = (opponent, epa / (attempts + sacks), rush_epa / carries)
    return by_game


def prepare(rows, stats):
    schedule = []
    ids = set()
    for row in rows:
        if row['game_type'] != 'REG':
            continue
        game = row['game_id']
        if game in ids:
            raise ValueError(f'Duplicate schedule game {game}')
        ids.add(game)
        schedule.append((date.fromisoformat(row['gameday']), int(row['season']), row))
    schedule.sort(key=lambda item: (item[0], item[2]['game_id']))

    # Passing attack and pass defense are updated jointly against the pregame opponent ratings.
    # Positive defense = more EPA allowed. Shrink every rating toward the league at season changes.
    attack, defense = defaultdict(float), defaultdict(float)
    rush_attack, rush_defense = defaultdict(float), defaultdict(float)
    last_game, seen = {}, defaultdict(int)
    last_season = 0
    i = 0
    for day, season, row in schedule:
        while i < len(schedule) and schedule[i][0] + LAG <= day:
            past_day, past_season, past = schedule[i]
            i += 1
            if past_season != last_season:
                attack = defaultdict(float, {k: .55 * v for k, v in attack.items()})
                defense = defaultdict(float, {k: .55 * v for k, v in defense.items()})
                rush_attack = defaultdict(float, {k: .55 * v for k,v in rush_attack.items()})
                rush_defense = defaultdict(float, {k: .55 * v for k,v in rush_defense.items()})
                last_game.clear()
                last_season = past_season
            h, a = past['home_team'], past['away_team']
            pairs = stats.get(past['game_id'], {})
            if set(pairs) != {h, a} or pairs[h][0] != a or pairs[a][0] != h:
                continue
            # The prior .02 is a fixed regularization anchor, not a statistic from the holdout.
            rh = clip(pairs[h][1] - (.02 + attack[h] + defense[a]), .9)
            ra = clip(pairs[a][1] - (.02 + attack[a] + defense[h]), .9)
            attack[h] += .13 * rh
            defense[a] += .13 * rh
            attack[a] += .13 * ra
            defense[h] += .13 * ra
            ru_h = clip(pairs[h][2] - (-.04 + rush_attack[h] + rush_defense[a]), .9)
            ru_a = clip(pairs[a][2] - (-.04 + rush_attack[a] + rush_defense[h]), .9)
            rush_attack[h] += .13 * ru_h
            rush_defense[a] += .13 * ru_h
            rush_attack[a] += .13 * ru_a
            rush_defense[h] += .13 * ru_a
            last_game[h] = last_game[a] = past_day
            seen[h] += 1
            seen[a] += 1

        h, a = row['home_team'], row['away_team']
        if min(seen[h], seen[a]) < 8 or last_season != season:
            continue
        spread, hp, ap, hs, aws = (number(row[k]) for k in
            ('spread_line', 'home_spread_odds', 'away_spread_odds', 'home_score', 'away_score'))
        if any(v is None for v in (spread, hp, ap, hs, aws)) or spread % 1 != .5 or abs(spread) > 35:
            continue
        if not all(100 <= abs(x) <= 1000 and x.is_integer() for x in (hp, ap)):
            continue
        if not all(x >= 0 and x.is_integer() for x in (hs, aws)):
            continue
        market_h, market_a = break_even(hp), break_even(ap)
        total = market_h + market_a
        if not 1 <= total <= 1.15:
            continue
        # Difference in expected passing EPA/dropback across the two offense/defense matchups.
        passing = clip(2 * ((attack[h] + defense[a]) - (attack[a] + defense[h])), 1)
        rest = (clip((last_game[a] - last_game[h]).days, 7) / 7) if h in last_game and a in last_game else 0
        rushing = clip(2 * ((rush_attack[h] + rush_defense[a]) - (rush_attack[a] + rush_defense[h])), 1)
        yield season, market_h / total, (passing, rest, rushing, day - timedelta(days=day.weekday())), int(hs - aws > spread)


def transform(rows, features):
    return [(s, p, tuple(x[i] for i in features), y) for s, p, x, y in rows]


def fit(rows):
    weights = [0.] * len(rows[0][2])
    for _ in range(200):
        grad = [0.] * len(weights)
        for _, market, features, y in rows:
            error = forecast(market, features, weights) - y
            for j, x in enumerate(features):
                grad[j] += x * error
        weights = [clip(w - .15 * (grad[j] / len(rows) + .05 * w), 1) for j,w in enumerate(weights)]
    return weights



def paired_interval(weeks, simulations=4000):
    """Descriptive paired calendar-week bootstrap; weeks may still be dependent."""
    events = list(weeks.values())
    if len(events) < 2:
        return None
    rng = Random(104)
    sample = []
    for _ in range(simulations):
        draws = rng.choices(events,k=len(events))
        sample.append(sum(v[0] for v in draws) / sum(v[1] for v in draws))
    sample.sort()
    return {'calendarWeeks':len(events),'simulations':simulations,
            'avgMarketMinusChallengerLogLoss':sum(v[0] for v in events)/sum(v[1] for v in events),
            'rough95PctInterval':[sample[int(.025*simulations)],sample[int(.975*simulations)-1]]}


def evaluate(rows):
    report = {'status': 'research_only', 'publishPicks': False, 'bySeason': {}}
    pooled = defaultdict(list)
    weeks = defaultdict(lambda:[0.,0])
    adjustments = []
    configurations = {'marketPlusRushing':(2,), 'marketPlusPassingRest':(0,1),
                      'marketPlusPassingRestRushing':(0,1,2)}
    for year in range(TEST_START, TEST_END + 1):
        train = [r for r in rows if r[0] < year]
        test = [r for r in rows if r[0] == year]
        if len(train) < MIN_TRAIN or not test:
            continue
        models = {'market':[(p,y) for _,p,_,y in test]}
        for name,features in configurations.items():
            weights = fit(transform(train,features))
            models[name] = [(forecast(p,x,weights),y) for _,p,x,y in transform(test,features)]
        for (_,_,x,y),(base,_),(rush,_) in zip(test,models['market'],models['marketPlusRushing'],strict=True):
            week = weeks[x[3]]
            week[0] += log(rush if y else 1-rush) - log(base if y else 1-base)
            week[1] += 1
            adjustments.append(abs(base-rush))
        report['bySeason'][year] = {'trainGames':len(train), **{name:metrics(preds) for name,preds in models.items()}}
        for name,preds in models.items():
            pooled[name].extend(preds)
    report['pooled'] = {k:{**metrics(v), 'predictedHomeCoverRate':sum(p for p,_ in v)/len(v),
                                       'observedHomeCoverRate':sum(y for _,y in v)/len(v)} for k,v in pooled.items()}
    if adjustments:
        report['rushingPairedUncertainty'] = paired_interval(weeks)
        report['rushingProbabilityShift'] = {'averageAbsolute':sum(adjustments)/len(adjustments),
                                             'largestAbsolute':max(adjustments)}
    if not pooled:
        report['status'] = 'insufficient_data'
    report['limitations'] = ['Archived closing half-point lines, not exact earlier pregame offers.',
                             'Two-day historical stats lag reduces leakage; publication vintages not independently verified.',
                             'Rushing EPA per carry entangles game script and QB scrambles; no verified starters or weather.',
                             'No whole-point pushes or live calls; bootstrap covers prediction-error variation, not full model-selection uncertainty. This does not qualify pick publication.']
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schedule', type=Path)
    parser.add_argument('team_files', nargs='+', type=Path)
    args = parser.parse_args()
    with args.schedule.open(newline='', encoding='utf-8') as file:
        report = evaluate(list(prepare(csv.DictReader(file), team_stats(args.team_files))))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
