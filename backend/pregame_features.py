"""Point-in-time context for later model experiments; no weights or provider I/O.

Only already-stored source receipts are used. Missing/partial data stays
explicit. A source URL is provenance, not proof of independent verification.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import isfinite
from urllib.parse import urlsplit

from .schedule_feed import normalize
from .matchup_signals import consensus, matchups
from .briefing import break_even
from .model_experiments import digest
from .providers import timestamp, quote_status
from .odds_config import US_BOOKS, SHARP_BOOK

VERSION = 'pregame-features-v1'
FACTORS = ('availability', 'efficiency', 'turnaround', 'market')
SIDES = ('home', 'away')
BOOK_ORDER = (*US_BOOKS, SHARP_BOOK)


def missing(reason):
    return {'status': 'unavailable', 'reason': reason}


def https(url):
    try:
        parts = urlsplit(url)
        return parts.scheme == 'https' and bool(parts.hostname) and not parts.username and not parts.password
    except (ValueError, TypeError, AttributeError):
        return False


def same_game(a, b):
    return (all(isinstance(a.get(k), str) and a[k] == b.get(k) for k in ('eventId', 'home', 'away'))
            and timestamp(a.get('kickoff')) is not None
            and timestamp(a.get('kickoff')) == timestamp(b.get('kickoff'))
            and a.get('league', b.get('league')) == b.get('league'))


def ref(item, observed=None):
    return {'snapshotId': item['snapshotId'], 'ingestedAt': item['ingestedAt'],
            'observedAt': observed or item['ingestedAt']}


def numeric(value, lo, hi):
    return type(value) in (int, float) and isfinite(value) and lo <= value <= hi


class Reader:
    """Cache bounded source windows across games in one research cycle."""
    def __init__(self, db, league):
        self.db, self.league, self.cache = db, league, {}
        self.windows = {}

    def recent(self, provider, target, limit=128):
        key = (provider, target, limit)
        if key not in self.cache:
            self.cache[key] = self.db.recent(provider, target, limit)
        return self.cache[key]

    def asof(self, provider, target, cutoff, limit=128):
        key = (provider,target,cutoff,limit)
        if key in self.windows:
            return self.windows[key]
        rows = []
        for item in self.recent(provider, target, limit):
            at = timestamp(item.get('ingestedAt'))
            if at and at <= cutoff and isinstance(item.get('data'),dict) and not item['data'].get('sample'):
                rows.append(item)
        self.windows[key] = sorted(rows, key=lambda r: (timestamp(r['ingestedAt']),r['snapshotId']), reverse=True)
        return self.windows[key]

    def _supplied(self, provider, row, cutoff):
        # Source observation time and actual receipt time are distinct.
        rows = []
        for target in (row['eventId'],self.league):
            for item in self.asof(provider,target,cutoff,32):
                data = item['data']
                seen = timestamp(data.get('observedAt'))
                stored = timestamp(item['ingestedAt'])
                if (seen and cutoff-timedelta(days=7) <= seen <= stored <= cutoff
                        and https(data.get('sourceUrl'))
                        and (target == self.league or same_game(data,row))):
                    rows.append((seen,stored,item))
        if not rows:
            return None
        latest = max(r[0] for r in rows)
        same = [r for r in rows if r[0] == latest]
        # Fail closed when a tied source timestamp has incompatible contents.
        if len(same)>1 and len({digest(r[2]['data']) for r in same}) != 1:
            return None
        return max(same,key=lambda r:(r[1],r[2]['snapshotId']))[2]

    def availability(self, row, cutoff):
        if self.league == 'nba':
            return self._nba_availability(row,cutoff)
        if self.league == 'ncaab':
            from .college_availability import availability
            return availability(self,row,cutoff)
        if self.league != 'nfl':
            return missing('unsupported_league')
        from .injuries import SOURCE
        # NFL game status is saved in the pregame decision (top flagged rows,
        # not a complete injury report). Never infer availability from absence.
        snapshots = self.asof('agent-decision','nfl',cutoff,1024)
        item = next((i for i in snapshots if i['data'].get('decisionKey') == row.get('decisionKey')
                     and same_game(i['data'],row)),None)
        # The original saved brief can predate kickoff by days. Prefer an
        # exact pre-scan recheck, retaining the original flag for comparison.
        checks = self.asof('nfl-pregame-flags', row['eventId'], cutoff, 8)
        latest = next((i for i in checks if same_game(i['data'],row)), None)
        if latest and (not item or timestamp(latest['ingestedAt']) >= timestamp(item['ingestedAt'])):
            item = latest
        snapshots = snapshots + checks
        if not item:
            return missing('nfl_player_status_receipt_missing')
        stored = timestamp(item['ingestedAt'])
        entries = []
        for e in item['data'].get('evidence') or []:
            checked = timestamp(e.get('checkedAt')) if isinstance(e,dict) else None
            if (checked and cutoff-timedelta(minutes=15) <= checked <= stored <= cutoff
                    and e.get('kind') == 'availability' and e.get('sourceUrl') == SOURCE
                    and e.get('status') in {'Out','Doubtful','Questionable'} and e.get('team') in (row['home'],row['away'])
                    and isinstance(e.get('player'),str) and e['player']):
                entries.append({k:e.get(k) for k in ('team','player','status','position','checkedAt')})
        if not entries:
            return missing('nfl_status_missing_or_stale')
        result = self._listed(row,entries,'flagged_rows_only',SOURCE,[ref(item)])
        for player in result.get('players', []):
            if player.get('position') != 'QB':
                continue
            current = timestamp(player['checkedAt'])
            # Same player, team, fixture and publisher. An omitted name proves nothing.
            history = []
            for old in snapshots:
                received = timestamp(old['ingestedAt'])
                if received >= current or not same_game(old['data'], row):
                    continue
                for e in old['data'].get('evidence') or []:
                    seen = timestamp(e.get('checkedAt')) if isinstance(e,dict) else None
                    if (seen and cutoff-timedelta(days=7) <= seen <= received
                            and e.get('sourceUrl') == SOURCE and e.get('kind') == 'availability'
                            and e.get('position') == 'QB' and e.get('player') == player['player']
                            and e.get('team') == player['team']
                            and e.get('status') in ('Out','Doubtful','Questionable')):
                        history.append((seen, e['status'], old))
            if history:
                latest = max(h[0] for h in history)
                statuses = {h[1] for h in history if h[0] == latest}
                if len(statuses) == 1:
                    player['priorFlag'] = statuses.pop()
                    prior = next(h[2] for h in history if h[0] == latest)
                    result['receipts'].append(ref(prior, latest.isoformat()))
        return result

    def _nba_availability(self,row,cutoff):
        from .nba_injuries import PDF, ET, TEAMS, STATE, matched_report
        from .nba_schedule import official_game
        tip = timestamp(row['kickoff'])
        if not tip or row['home'] not in TEAMS or row['away'] not in TEAMS:
            return missing('nba_identity_unverified')
        day = tip.astimezone(ET).date().isoformat()
        schedules = self.asof('nba-official-schedule',day,cutoff,32)
        if not schedules:
            return missing('nba_official_schedule_missing')
        sched = schedules[0]
        try:
            game = official_game(sched['data'].get('games') or [],row)
        except (ValueError,KeyError,TypeError,AttributeError):
            game = None
        if not game or game['status'] != 1 or cutoff >= min(tip,timestamp(game['tip'])):
            return missing('nba_official_matchup_or_tip_unverified')
        reports = self.asof('nba-official','injuries',cutoff,128)
        if not reports:
            return missing('nba_report_missing')
        # Newest actually observed receipt only; don't resurrect older statuses.
        item = reports[0]
        data = item['data']
        published = timestamp(data.get('publishedAt'))
        valid_url = PDF.fullmatch(data.get('url','') or '')
        try:
            url_time = datetime.strptime(' '.join(valid_url.groups()),'%Y-%m-%d %I_%M%p').replace(tzinfo=ET) if valid_url else None
        except ValueError:
            url_time = None
        if not (published and url_time and published == url_time
                and cutoff-timedelta(minutes=60) < published <= timestamp(item['ingestedAt']) <= cutoff):
            return missing('nba_report_stale_or_unverified')
        rows = data.get('rows')
        if not isinstance(rows,list) or any(not isinstance(r,dict) or not all(k in r for k in ('team','matchup','player','status')) for r in rows):
            return missing('nba_report_parse_unverified')
        _,matched = matched_report(data,{**row,'kickoff':game['tip']},cutoff)
        team_names = {TEAMS[row[side]]:row[side] for side in SIDES}
        entries = [{'team':team_names[TEAMS[r['team']]],'player':r['player'],'status':r['status']}
                   for r in matched if r['status'] in STATE and isinstance(r['player'],str) and r['player']]
        out = self._listed(row,entries,'listed_players_only',data['url'],
                           [ref(sched),ref(item,data['publishedAt'])])
        if out['status'] != 'unavailable':
            out["officialTip"] = game["tip"]
            self._attach_minutes(out,row,cutoff)
        return out

    def _listed(self,row,entries,scope,source,refs):
        grouped = defaultdict(list)
        for e in entries:
            grouped[(e['team'],e['player'])].append(e)
        if any(len({e['status'] for e in vals}) != 1 for vals in grouped.values()):
            return missing('conflicting_player_status')
        players = [vals[0] for _,vals in sorted(grouped.items())]
        if not players:
            return missing('no_exact_listed_status')
        by_side = {side:dict(Counter(e['status'] for e in players if e['team']==row[side]))
                   for side in SIDES}
        return {'status':'partial','scope':scope,'bothTeamsListed':all(by_side.values()),
                'counts':by_side,'players':players,'sourceUrl':source,'receipts':refs,
                'unlistedPlayerStatus':'unknown','fullRosterVerified':False}

    def _attach_minutes(self, out, row, cutoff):
        item = self._supplied('nba-minutes',row,cutoff)
        rotation = False
        if not item:
            item = self._ratings(row,cutoff)
            rotation = True
        if not item:
            out['minutesStatus'] = 'unavailable'
            return
        data = item['data']
        players = data.get('players')
        if rotation:
            if not https(data.get('rotationUrl')):
                out['minutesStatus'] = 'unavailable'
                return
            players = []
            for side in SIDES:
                teams = [v for name,v in data['teams'].items() if normalize(name)==normalize(row[side])]
                if len(teams)!=1:
                    continue
                last = timestamp(teams[0].get('lastStart'))
                if last and cutoff-timedelta(days=7)<=last<=timestamp(data['through']):
                    players.extend(dict(p,team=row[side]) for p in teams[0].get('players',[]))
            out['minutesScope'] = 'last_five_team_games'

        if not isinstance(players,list):
            out['minutesStatus'] = 'unavailable'
            return
        grouped = defaultdict(list)
        for p in players:
            if (isinstance(p,dict) and p.get('team') in (row['home'],row['away'])
                    and isinstance(p.get('player'),str) and numeric(p.get('minutes'),0,48)):
                grouped[(p['team'],p['player'])].append(p)
        # Exact source name only. No inferred replacement or impact coefficient.
        def source_name(name):
            if rotation and name.count(',') == 1:
                last, first = name.split(',')
                return first.strip()+' '+last.strip()
            return name
        flagged = defaultdict(set)
        for p in out['players']:
            if p['status'] != 'Available':
                flagged[p['team']].add(source_name(p['player']))
        count = 0
        for player in out['players']:
            name = source_name(player['player'])
            vals = grouped[(player['team'],name)]
            if len(vals) == 1:
                player['observedAverageMinutes'] = vals[0]['minutes']
                starts = vals[0].get('startsLastFive')
                if rotation and type(starts) is int and 0 <= starts <= 5:
                    player['startsLastFive'] = starts
                if rotation and player['status'] == 'Out':
                    from .rotation_signals import minutes_gain
                    teammates = [v[0] for (team,_),v in grouped.items()
                                 if team == player['team'] and len(v) == 1]
                    gain = minutes_gain(vals[0], teammates, flagged[player['team']])
                    if gain is not None:
                        player['teammateMinutesGain'] = gain
                count += 1
        out['minutesStatus'] = 'partial' if count else 'unmatched'
        out['minutesMatchedPlayers'] = count
        out['minutesSourceUrl'] = data['rotationUrl' if rotation else 'sourceUrl']
        out['receipts'].append(ref(item,data['observedAt']))

    def _ratings(self,row,cutoff):
        item = self._supplied(self.league+'-ratings',row,cutoff)
        if item and 'through' in item['data']:
            through = timestamp(item['data']['through'])
            if not through or not cutoff-timedelta(days=7) <= through < timestamp(item['data']['observedAt']):
                return None
        return item

    def efficiency(self,row,cutoff):
        if self.league == 'nfl':
            from .nfl_margin import features, FEATURES
            from .nfl_matchup_stats import ET, SOURCE
            day = timestamp(row['kickoff']).astimezone(ET).date().isoformat()
            from .nfl_signals import PROVIDER, EXTRA, wind
            items = [item for provider in (PROVIDER,'nfl-shadow','nfl-shadow-research')
                     for item in self.asof(provider,day,cutoff,128)]
            for item in sorted(items,key=lambda i:timestamp(i['ingestedAt']),reverse=True):
                matches = [r for r in item['data'].get('rows') or [] if isinstance(r,dict) and same_game(r,row)]
                if len(matches) != 1:
                    if matches:
                        return missing('ambiguous_nfl_stats_context')
                    continue
                stats = matches[0].get('nflMatchupStats') or {}
                seen = timestamp(stats.get('observedAt'))
                if not (seen and cutoff-timedelta(days=7) <= seen <= timestamp(item['ingestedAt']) <= cutoff
                        and stats.get('source') == SOURCE):
                    return missing('nfl_efficiency_stale_or_unverified')
                x = features(stats.get('teams') or {},row['home'],row['away'])
                if x is None:
                    return missing('nfl_efficiency_team_history_missing')
                values = dict(zip(FEATURES,x))
                h,a = (stats['teams'][row[k]] for k in SIDES)
                for name,_,_ in EXTRA:
                    off,allowed = name+'Off',name+'Allowed'
                    if all(numeric(t.get(k),-10,10) for t in (h,a) for k in (off,allowed)):
                        values[name+'Matchup'] = h[off]+a[allowed]-a[off]-h[allowed]
                receipts = [ref(item,stats['observedAt'])]
                weather = wind(self,row,cutoff)
                if weather:
                    values['passingWindInteraction'] = x[0]*weather[0]
                    receipts.append(weather[1])
                return {'status':'available','values':values,'sourceUrl':SOURCE,'receipts':receipts}
            return missing('nfl_efficiency_receipt_missing')
        item = self._ratings(row,cutoff)
        if not item:
            return missing('ratings_missing_or_stale')
        data = item['data']
        teams = data.get('teams')
        if not isinstance(teams,dict) or normalize(row['home'])==normalize(row['away']):
            return missing('matched_rating_values_missing')
        key = 'netRating' if self.league == 'nba' or data.get('method') else 'adjEm'
        def lookup(side):
            matches = [v for name,v in teams.items() if normalize(name)==normalize(row[side])]
            if len(matches)!=1 or not isinstance(matches[0],dict):
                return None
            if data.get('through'):
                last = timestamp(matches[0].get('lastStart'))
                # A current season export can include a team on an academic break.
                max_gap = 21 if self.league=='ncaab' else 7
                if not last or not cutoff-timedelta(days=max_gap)<=last<=timestamp(data['through']):
                    return None
            return matches[0]
        h,a = lookup('home'),lookup('away')
        vals = {}
        for metric,lo,hi in ((key,-100,100),('pace',30,150),('opponentAdjustedNet',-100,100),('starterContinuity',0,1)):
            if metric=='starterContinuity' and not https(data.get('rotationUrl')):
                continue
            if isinstance(h,dict) and isinstance(a,dict) and numeric(h.get(metric),lo,hi) and numeric(a.get(metric),lo,hi):
                vals[metric] = {'home':h[metric],'away':a[metric],'homeMinusAway':h[metric]-a[metric]}
        if h and a and data.get('contextVersion') in (3, 4) and data.get('rolling'):
            vals.update(matchups(h.get('fourFactors', {}), a.get('fourFactors', {})))
        if not vals:
            return missing('matched_rating_values_missing')
        return {'status':'available' if key in vals and 'pace' in vals else 'partial','values':vals,
                'rotationSourceUrl':data.get('rotationUrl'),
                'sourceUrl':data['sourceUrl'],'receipts':[ref(item,data['observedAt'])],
                'through':data.get('through'),'lastStarts':{'home':h.get('lastStart'),'away':a.get('lastStart')},
                'scope':data.get('method','supplied_source_snapshot_not_independent_confirmation')}

    def turnaround(self,row,cutoff):
        # Positive observations of previous completed games only. Does not
        # claim complete schedules, time rested, travel or absence of other games.
        tip = timestamp(row['kickoff'])
        entries = defaultdict(list)
        lookback = timedelta(days=8 if self.league == 'nfl' else 7)
        for item in self.asof('odds-finals',self.league,cutoff,512):
            stored = timestamp(item['ingestedAt'])
            for f in item['data'].get('results') or []:
                if not isinstance(f,dict) or f.get('sample') or f.get('league',self.league)!=self.league:
                    continue
                start,updated = timestamp(f.get('kickoff')),timestamp(f.get('providerUpdatedAt'))
                if (not all(isinstance(f.get(k),str) and f[k] for k in ('eventId','home','away'))
                        or f['home']==f['away'] or f['eventId']==row['eventId']
                        or not start or not updated or not tip-lookback <= start < updated <= stored <= cutoff
                        or not all(type(f.get(k)) is int and 0 <= f[k] <= 250 for k in ('homeScore','awayScore'))):
                    continue
                entries[f['eventId']].append((start,updated,item,f))
        candidates, conflicted_teams = [],set()
        for vals in entries.values():
            if len({(v[0],v[3]['home'],v[3]['away']) for v in vals}) != 1:
                conflicted_teams.update(t for v in vals for t in (v[3]['home'],v[3]['away']))
                continue
            latest = max(v[1] for v in vals)
            current = [v for v in vals if v[1]==latest]
            if len({(v[3]['homeScore'],v[3]['awayScore']) for v in current}) != 1:
                conflicted_teams.update(t for v in vals for t in (v[3]['home'],v[3]['away']))
                continue
            candidates.append(min(current,key=lambda v:v[2]['snapshotId']))
        ratings = None
        if self.league in ('nba','ncaab'):
            from .training_results import supplement
            from .season_archive import supplement as archive
            from .basketball_signals import venue_change
            key = ('schedule_context',cutoff)
            if key not in self.windows:
                games = []
                supplement(self.db,self.league,cutoff,7,games,Counter())
                archive(self.db,self.league,cutoff,7,games)
                self.windows[key] = games
            live_starts = defaultdict(list)
            for start,_,_,f in candidates:
                for side in SIDES:
                    live_starts[normalize(f[side])].append(start)
            wanted = {normalize(row[k]) for k in SIDES}
            for g in self.windows[key]:
                teams = {normalize(g[k]) for k in SIDES}
                if not wanted.intersection(teams):
                    continue
                start = timestamp(g['kickoff'])
                if not tip-lookback<=start<cutoff:
                    continue
                # Prefer live finals for the same team and scheduled start.
                if any(abs(start-t)<=timedelta(minutes=15) for team in teams for t in live_starts[team]):
                    continue
                stored = g['resultObservedAt']
                candidates.append((start,timestamp(stored),dict(snapshotId=g['resultSnapshotId'],ingestedAt=stored),
                                   dict(g,providerUpdatedAt=stored)))
            ratings = self._ratings(row,cutoff)
        sides,refs = {},[]
        for side in SIDES:
            team = row[side]
            if normalize(team) in map(normalize,conflicted_teams):
                continue
            found = [v for v in candidates if normalize(team) in (normalize(v[3]['home']),normalize(v[3]['away']))]
            if not found:
                continue
            latest = max(v[0] for v in found)
            matches = [v for v in found if v[0]==latest]
            if len(matches)!=1:
                continue
            start,updated,item,f = matches[0]
            hours = (tip-start).total_seconds()/3600
            sides[side] = {'previousObservedEventId':f['eventId'],'previousKickoff':start.isoformat(),
                           'hoursBetweenScheduledStarts':hours,'shortObservedTurnaround':hours <= (144 if self.league=='nfl' else 30)}
            recent = [v for v in found if tip-v[0]<=timedelta(hours=96)]
            sides[side]['observedGamesLast96h'] = len(recent)
            for v in recent or matches:
                refs.append(ref(v[2],v[3]['providerUpdatedAt']))
            if ratings:
                change = venue_change(ratings['data'],row,team,start)
                if change is not None:
                    sides[side]['changedVenueSinceObservedGame'] = change
                    refs.append(ref(ratings,ratings['data']['observedAt']))
        if not sides:
            return missing('prior_completed_game_not_verified')
        return {'status':'partial','values':sides,'receipts':refs,
                'scope':'observed_prior_start_only_not_complete_rest_or_travel','bothTeamsObserved':len(sides)==2}

    def market(self,row,cutoff,snapshot,offers,evaluated):
        if not snapshot or timestamp(snapshot.get('ingestedAt')) != cutoff:
            return missing('no_exact_cutoff_quote_snapshot')
        pairs = _pairs(offers,row,cutoff)
        book = evaluated.get('bookKey') if evaluated else next((b for b in BOOK_ORDER if b in pairs),None)
        if book not in pairs:
            return missing('no_exact_two_sided_reference')
        home,away,p = pairs[book]
        prior = None
        for item in self.asof('odds',f'{self.league}:spreads',cutoff,128):
            at = timestamp(item['ingestedAt'])
            if not timedelta(minutes=5) <= cutoff-at <= timedelta(hours=6):
                continue
            old = _pairs(item['data'].get('quotes') or [],row,at).get(book)
            if not old:
                continue
            old_home,old_away,old_p = old
            old_updates = [timestamp(q['providerUpdatedAt']) for q in (old_home,old_away)]
            new_updates = [timestamp(q['providerUpdatedAt']) for q in (home,away)]
            if any(x>y for x,y in zip(old_updates,new_updates)) or any(
                x==y and (q['line'],q['odds'])!=(r['line'],r['odds'])
                for x,y,q,r in zip(old_updates,new_updates,(old_home,old_away),(home,away))
            ):
                continue
            prior = {'homeLine':old_home['line'],'homeOdds':old_home['odds'],'awayOdds':old_away['odds'],
                     'capturedAt':item['ingestedAt'],'hoursEarlier':(cutoff-at).total_seconds()/3600,
                     'homeLineMovement':home['line']-old_home['line'],
                     'priorHomeNoVigProbability':old_p if old_home['line']==home['line'] else None,
                     'sameLinePriceMovement':p-old_p if old_home['line']==home['line'] else None,
                     'receipt':ref(item)}
            break
        others = [{'bookKey':b,'homeOdds':h['odds'],'awayOdds':a['odds'],'homeNoVigProbability':v}
                  for b,(h,a,v) in sorted(pairs.items()) if b!=book and h['line']==home['line']]
        return {'status':'available' if prior else 'partial','bookKey':book,'homeLine':home['line'],
                'homeOdds':home['odds'],'awayOdds':away['odds'],'capturedAt':snapshot['ingestedAt'],
                'homeNoVigProbability':p,'prior':prior,'otherBooksSameLine':others,
                'consensus':consensus(pairs,book,cutoff),
                'receipts':[ref(snapshot)]+([prior['receipt']] if prior else [])}

    def freeze(self,row,now,cutoff,*,snapshot=None,offers=(),evaluated=None):
        def guarded(name, callback):
            try:
                return callback()
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
                return missing(name+'_source_validation_failed')
        body = {'version':VERSION,'league':self.league,'eventId':row['eventId'],'home':row['home'],
                'away':row['away'],'kickoff':row['kickoff'],'frozenAt':now.isoformat(),'asOf':cutoff.isoformat(),
                'factors':{'availability':guarded('availability',lambda:self.availability(row,cutoff)),
                           'efficiency':guarded('efficiency',lambda:self.efficiency(row,cutoff)),
                           'turnaround':guarded('turnaround',lambda:self.turnaround(row,cutoff)),
                           'market':guarded('market',lambda:self.market(row,cutoff,snapshot,offers,evaluated))},
                'recommendationsEnabled':False}
        return {**body,'digest':digest(body)}


def _pairs(offers,row,at):
    grouped = defaultdict(list)
    for q in offers:
        if (isinstance(q,dict) and same_game(q,row) and q.get('market')=='Spread'
                and q.get('period','full_game')=='full_game' and q.get('bookKey') in BOOK_ORDER
                and q.get('selection') in (row['home'],row['away'])):
            grouped[q['bookKey']].append(q)
    out = {}
    for book,legs in grouped.items():
        if len(legs)!=2 or {q['selection'] for q in legs}!={row['home'],row['away']}:
            continue
        h,a = sorted(legs,key=lambda q:q['selection']!=row['home'])
        if not all(numeric(q.get('line'),-60,60) and not q['line']%.5
                   and type(q.get('odds')) is int and 100<=abs(q['odds'])<=1000
                   and q.get('providerUpdatedAt') and quote_status(q,at)=='current' for q in legs):
            continue
        if h['line']!=-a['line']:
            continue
        hp,ap = break_even(h['odds']),break_even(a['odds'])
        if 1<=hp+ap<=1.15:
            out[book]=(h,a,hp/(hp+ap))
    return out


def verified_packet(row,registered):
    packet = row.get('pregameFeatures')
    if not isinstance(packet,dict):
        return None
    try:
        cutoff, frozen, tip = timestamp(packet['asOf']),timestamp(packet['frozenAt']),timestamp(row['kickoff'])
        if (packet['version'] != VERSION or packet['digest'] != digest({k:v for k,v in packet.items() if k!='digest'})
                or not same_game(packet,row) or frozen!=registered or not cutoff or not tip
                or not timedelta(minutes=60)<=tip-frozen<=tip-cutoff<=timedelta(minutes=75)
                or set(packet['factors'])!=set(FACTORS)):
            return None
        for f in packet['factors'].values():
            if f['status'] not in ('available','partial','unavailable'):
                return None
            if f['status']!='unavailable' and not f.get('receipts'):
                return None
            for r in f.get('receipts',[]):
                if not (type(r['snapshotId']) is int and r['snapshotId']>0
                        and timestamp(r['observedAt'])<=timestamp(r['ingestedAt'])<=cutoff):
                    return None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None
    return packet


def market_label_offer(row,packet):
    """Independent home-side outcome label when the primary model abstains."""
    if not packet:
        return None
    m = packet['factors']['market']
    if m.get('status') not in ('available','partial') or not numeric(m.get('homeNoVigProbability'),0,1):
        return None
    if not all(m.get(k) is not None for k in ('bookKey','homeLine','homeOdds','capturedAt')):
        return None
    label = {'selection':row['home'],'line':m['homeLine'],'odds':m['homeOdds'],
             'bookKey':m['bookKey'],'capturedAt':m['capturedAt']}
    cutoff = timestamp(packet['asOf'])
    pair = _pairs(row.get('offers') or [],row,cutoff).get(m['bookKey'])
    if not pair or timestamp(m['capturedAt']) != cutoff:
        return None
    home,away,p = pair
    if (not all(home.get(k)==v for k,v in label.items())
            or away.get('odds')!=m.get('awayOdds') or away.get('capturedAt')!=m['capturedAt']
            or abs(p-m['homeNoVigProbability'])>1e-9):
        return None
    return {**label,'marketCoverGivenNoPush':m['homeNoVigProbability']}
