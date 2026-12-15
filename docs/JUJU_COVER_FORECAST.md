# Juju cover forecast: NFL research cut

The decision card should answer **which side, at what spread, how likely it is
to cover, and what genuinely moved that estimate**. Hide price break-even in
the decision math. Research can be useful even where no model qualifies.

- **Pass:** no credible edge at current price, or the evidence/model isn't ready.
  Use “cover chance not yet validated” in the latter case, not 50%.
- **Watch:** name a concrete unresolved lineup or price condition and what
  would change the call; do not treat it as a weaker recommendation.
- **Pick:** a calibrated model on independently tested inputs clears the exact
  offer after estimation uncertainty. A “strong” label needs a larger robust
  edge, not a high raw cover rate. Keep projected win, push and loss separate
  on integer spreads. Show which inputs moved the forecast and which were
  context only; fitted associations are not causal claims.

## First result (Dec 10, 2026)

A reproducible walk-forward replay of 616 held-out 2022–25 NFL regular-season
half-point spreads used archived paired closing prices. Comparing the same
games, odds-only log loss was 0.692153 and Brier loss 0.249504 (lower is better);
market plus opponent-adjusted passing was 0.692212 / 0.249533, and market plus
passing and rest was 0.692226 / 0.249540. Differences were small and did not
justify shipping. This ran a candidate team rating on real data, not a live
prediction, and does not rule out a better model with genuine lineup inputs.

Inputs: [nflverse game data](https://github.com/nflverse/nfldata/blob/master/data/games.csv)
and [nflverse weekly team stats](https://nflreadr.nflverse.com/reference/load_team_stats.html)
(2014–25), using prior games' passing EPA divided by pass attempts plus sacks.
Download the CSVs locally; no source data or credentials are in this branch.

```sh
python -m backend.nfl_cover_replay games.csv stats_team_week_*.csv
```

## Qualification sequence

1. Capture exact spread and payout, book, observation time, and immutable
   timestamped official QB availability for each game. Join to projected and
   replacement QB efficiency based on prior games only. Never use a hindsight
   starter field. Use web search to verify/attribute late developments, not
   to produce arbitrary point adjustments.
2. Compare market only, matchup only, and market plus signal at a common
   pre-kickoff cutoff on future games. Test signal families separately before
   combining. Score calibration, Brier/log loss, uncertainty and decision-
   level value for the exact offer; log passes as well as candidates. Closing
   lines are diagnostic, not an early-window input or label for model value.
3. NFL: validate availability first; test strong wind separately for totals.
   NBA: expected minutes and player impact, then rest/travel. Men's college:
   opponent-adjusted efficiency, pace and neutral venues. Approve metrics for
   each league/market separately; unsourced or untested notes stay in evidence.

## Nonlinear challenger (Dec 12, 2026)

Added a shallow, strongly regularized histogram gradient-boosted classifier
and a pre-specified blend that puts 75% weight on the no-vig market and 25%
on the challenger. They used the same 616 offers and prior-season training
folds as the earlier passing/rest run.

| Candidate | Held-out log loss ↓ | Brier ↓ |
| --- | ---: | ---: |
| No-vig market | 0.692153 | 0.249504 |
| Boosted | 0.695969 | 0.251405 |
| 75% market / 25% boosted | 0.692422 | 0.249638 |

Both nonlinear candidates performed worse. This experiment did not test
per-game lineup inputs or as-of book prices. It is an NFL benchmark, not
NBA or college validation, and publishes nothing. Do not tune on these
same held-out seasons until the result looks good.

```sh
OMP_NUM_THREADS=1 python -m backend.nfl_nonlinear_replay games.csv team-*.csv
```

Run with the research/test dependencies in `backend/requirements-dev.txt`.
