# Historical team results (descriptive research only)

History is kept in an append-only `team-results-history` snapshot, separate from
`odds-finals`, prospective forecasts, grades and model features. No paid provider
calls are made by this import or by a matchup read. Imported results are never
used to retroactively settle an offer. The latest **saved** games and averages
do not represent independently verified season completeness.

## NFL dry run

Fetch the reviewed NFL schedule CSV from the pinned nflverse revision, retain
the attribution and revision, then run from the repository root:

```sh
python -m backend.team_history --league nfl --season 2026 --input /path/to/games.csv --revision 4c75a0f610f3a13d96da5c6dc956c77ad1c4e83b --output /tmp/nfl-history.json
```

Source: https://github.com/nflverse/nfldata/blob/4c75a0f610f3a13d96da5c6dc956c77ad1c4e83b/data/games.csv
and https://github.com/nflverse/nflverse-data/releases/tag/schedules
(nflverse and underlying providers; review dataset rights before public launch).
Dry run validates exact source IDs, team mappings, regular-season completed
scores, timestamps, duplicates and conflicts. It excludes games within four
hours of import, unscored fixtures, and other seasons. No write is made.

## Authorized staging import

Run the same command with `--apply-staging` from an authorized Juju staging
runtime with its existing PostgreSQL connection and `JUJU_DB_SCHEMA=juju_staging_v1`.
The command checks the configured private schema and backend before appending,
and avoids immediately repeated identical imports. It refuses local or non-staging
writes. Do not copy or expose connection secrets.

## NBA / NCAAB

The normalized CSV importer accepts an authorized provider export with columns
`eventId,home,away,kickoff,homeScore,awayScore,status`. Use exact Juju team names
and timezone-aware kickoff timestamps. The status must be explicitly `final`;
the season argument is the starting year (e.g. 2026 for 2026–27).
NBA: BALLDONTLIE Games; college: CollegeBasketballData Games. Both require
authorized access and verification of team identity, completeness and applicable
terms; no account or subscription is configured by this change.

Until full imports exist, matchup history falls back to the bounded saved
Odds API finals receipts, with timestamp/score validation and ambiguous events
excluded. Never combine cross-provider IDs for a single team history. If the
history lacks a team or period, do not impute data. The UI labels saved samples
and source timestamps; the season averages use returned records and the chart
shows the 10 latest saved games.

## Release acceptance

- Inspect data coverage per league/team and cross-check with independent game results.
- Refresh imports on an explicit approved schedule; no changes to collector cadence here.
- Verify hosted game detail response time and source timestamps with real records.
- Complete provider rights review before public availability.
