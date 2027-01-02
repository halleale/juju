"""Cross-check small basketball start changes without modifying quotes or source receipts."""
from collections import defaultdict
from datetime import timedelta

from .agent_cycle import event_identity, settle
from .providers import timestamp
from .alternate_scores import url as alternate_url
from .schedule_feed import ET, normalize, source_url

MAX_SHIFT = timedelta(minutes=15)


class Scoreboards:
    def __init__(self, db, league, now, finals=None):
        self.db, self.league, self.now = db, league, now
        self.days = {}
        self.finals = finals
        self.by_team = None

    def confirm(self, row, frozen, final, *, graded_at=None):
        original, actual = event_identity(row), event_identity(final)
        league = self.league
        if (league not in ('nba', 'ncaab') or row.get('league') != league or row.get('sample')
                or final.get('league', league) != league or not original or not actual
                or original[:3] != actual[:3] or not frozen or final.get('sample')
                or final.get('completed', True) is not True
                or str(final.get('status', 'final')).lower() not in ('completed', 'final')):
            return None
        start, revised = original[-1], actual[-1]
        day = start.astimezone(ET).date().isoformat()
        updated = timestamp(final.get('providerUpdatedAt'))
        if (not timedelta(0) < abs(start - revised) <= MAX_SHIFT
                or revised.astimezone(ET).date().isoformat() != day
                or not updated or not frozen < min(start, revised) <= max(start, revised) < updated <= self.now
                or not all(type(final.get(k)) is int and 0 < final[k] <= 250 for k in ('homeScore','awayScore'))
                or final['homeScore'] == final['awayScore']):
            return None
        # A correction or a second provider ID for this fixture needs review.
        if self.finals is None:
            from .settlement_review import _receipts
            self.finals = _receipts(self.db, league, self.now)
        records, truncated = self.finals
        if truncated or not records.get(original[0]):
            return None
        if self.by_team is None:
            self.by_team = defaultdict(set)
            for receipts in records.values():
                for _, _, other, _ in receipts:
                    key = event_identity(other)
                    if key:
                        self.by_team[key[1:3]].add((key[0], key[-1]))
        if any(event != original[0] and abs(tip - revised) <= 2 * MAX_SHIFT
               for event, tip in self.by_team[actual[1:3]]):
            return None
        for _, _, other, duplicate in records[original[0]]:
            if (duplicate or event_identity(other) != actual
                    or any(other.get(k) != final[k] for k in ('homeScore', 'awayScore'))):
                return None
        if day not in self.days:
            daily = self.db.recent('training-finals-' + league, day, 64)
            partial = self.db.recent('intraday-finals-' + league, day, 64)
            alternate = self.db.recent('alternate-finals-' + league, day, 64)
            self.days[day] = sorted([(s, False, 'espn') for s in daily] +
                                    [(s, True, 'espn') for s in partial] +
                                    [(s, True, 'nba' if league == 'nba' else 'ncaa') for s in alternate],
                                    key=lambda item: item[0]['snapshotId'])
        receipts = self.days[day]
        if len(receipts) >= 64:
            return None
        pair = tuple(normalize(row[k]) for k in ('home', 'away'))
        if not all(pair) or pair[0] == pair[1]:
            return None
        proof = None
        by_source = {}
        for snap, partial, source in receipts:
            data, observed = snap['data'], timestamp(snap['ingestedAt'])
            if data.get('sample') or data.get('ok') is not True or not observed or observed > self.now:
                continue
            expected = source_url(league,day) if source == 'espn' else alternate_url(league,day)
            if data.get('day') != day or data.get('sourceUrl') != expected:
                return None
            matches = []
            for game in data.get('games') or []:
                if not isinstance(game, dict) or not all(isinstance(game.get(k), str) for k in ('home','away')):
                    return None
                names = tuple(normalize(game[k]) for k in ('home','away'))
                if set(names).intersection(pair):
                    if names != pair:
                        return None
                    matches.append(game)
            if partial and not matches:
                continue  # This game had not finished during the earlier scan.
            if len(matches) != 1:
                return None
            game = matches[0]
            tip = timestamp(game.get('kickoff'))
            key = game.get('sourceEventId')
            if (not isinstance(key, str) or not key.isdigit() or game.get('eventId') != f'{source}:{league}:{key}'
                    or sum(g.get('eventId') == game['eventId'] for g in data['games']) != 1
                    or not tip or tip.astimezone(ET).date().isoformat() != day
                    or not frozen < tip or max(start, revised, tip) >= observed
                    or max(abs(tip - start), abs(tip - revised)) > MAX_SHIFT
                    or any(type(game.get(k)) is not int or game[k] != final[k] for k in ('homeScore','awayScore'))):
                return None
            # Identifiers are local to their own feed. Every source must
            # agree on teams and scores, even after the first grade.
            if by_source.setdefault(source,(key,tip)) != (key,tip):
                return None
            if not proof:
                if graded_at and observed > graded_at:
                    return None
                proof = dict(scoreboardSnapshotId=snap['snapshotId'], scoreboardEventId=game['eventId'],
                             scoreboardKickoff=tip.isoformat(), finalKickoff=revised.isoformat(),
                             originalKickoff=start.isoformat(), sourceUrl=data['sourceUrl'])
        return proof


def grade_offers(offers, final, proof):
    if not proof:
        return settle(offers, final)
    # Use the original identity only for spread arithmetic. Keep both source times.
    grades = settle(offers, dict(final, kickoff=proof['originalKickoff']))
    return [dict(g, reconciliation=proof) for g in grades]
