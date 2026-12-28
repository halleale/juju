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

## Reviewed basketball JSON exports

For the authorized provider raw exports, use `--team-map /path/to/reviewed-teams.json`
with `--input /path/to/export.json`. NBA expects an array of unmodified
BALLDONTLIE Games response pages (including data and meta), ending in a page
with no next cursor. NCAAB expects an array of arrays of CollegeBasketballData
Games results; use bounded date ranges strictly below the 3,000-record limit.
Retrieve complete regular-season exports using the provider account outside of
this importer. The importer makes no network requests, has no keys, and does
not verify export completeness beyond structural checks. Every encountered
final team's provider ID and exact source name must be reviewed; explicitly
set jujuName to null to exclude a non-covered team (including its games).
Do not guess aliases. Example mapping shape (illustrative IDs, not a real mapping):
```json
{"123":{"sourceName":"School Name","jujuName":"School Name Mascot"}}
```
Retain original exports and reviewed mappings; the packet revision hashes both.
Review exclusions and coverage before importing. Do not replace a full packet
with a partial export.

NBA schema: https://docs.balldontlie.io/
College schema: https://api.collegebasketballdata.com/api/games

## NFL historical lines

The pinned nflverse schedule's spread_line is positive when home is favored;
it is converted to the usual signed team handicap. The total_line is used
only when valid. Source definition:
https://nflreadr.nflverse.com/articles/dictionary_schedules.html
Market records are descriptive, not simulated wagers, and do not claim a
closing line or a specific bookmaker. Missing lines are excluded from
W–L–P and O–U–P counts, with sample denominators shown. Older packets without
lines remain usable; rerun the approved NFL import to add the fields. No
basketball market lines are assumed and no current odds are applied to past games.
