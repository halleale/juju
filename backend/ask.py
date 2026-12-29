"""Grounded Ask Juju answers from frozen research, snapshots, and graded history."""
from datetime import timedelta
import json
import os
import re
from urllib.request import Request, urlopen

from .performance import league_performance
from .reasoning import brief, frozen_packet, llm_configured
from .providers import timestamp
from .research_view import ET, LEAGUES, game, slate
from .store import utcnow
from .thesis import scenario_stress

LINE_ASK = re.compile(r'(?:spread|line|moves? to|what if).*?([+-]?\d+(?:\.\d+)?)', re.I)


def answer(db, question, league=None, event_id=None, now=None, transport=None, history=None):
    now = now or utcnow()
    text = (question or '').strip()
    if not text:
        return _reply('Ask a question about a saved game, a follow-up, or the graded research record.', [], now)
    lowered = text.lower()
    if re.search(r'\b(pick|who will win|what is the probability|probability .* cover|give me the pick|should i bet)\b', lowered):
        return _reply('Juju cannot give a pick or a cover probability. Public recommendations stay gated until a league beats the market out of sample. I can explain the frozen offer, the sourced case, or the graded research record.',
                      [], now)
    if event_id and league:
        row = game(db, league, event_id, now)
        if not row:
            return _reply('No frozen research is saved for that game. Juju does not invent a briefing.', [], now)
        pair = _opponents(text, [row])
        if pair and (not _matching_games([row], text)
                     or (_requested_day(lowered, now) or _game_day(row)) != _game_day(row)):
            return _missing_pair(now)
        return _answer_for_game(row, text, now, transport, history)
    if not _opponents(text, []) and re.search(r'\b(how has|record|done on|performance|clv|calibrat)', lowered):
        return _performance_answer(db, lowered, now)
    board = slate(db, league if league in LEAGUES else None, now)
    games = [g for group in board['leagues'].values() for g in group['games']]
    matches = _matching_games(games, lowered)
    if not matches and _opponents(text, games):
        return _missing_pair(now)
    day = _requested_day(lowered, now)
    if not matches and day and history and re.fullmatch(
            r'(?:on )?(?:today|tonight|tomorrow|\d{4}-\d{2}-\d{2})[?.!]?', lowered):
        # A date-only reply can narrow the preceding ambiguous question.
        last = history[-1]
        if (last.get('reply') or {}).get('needsMatchup'):
            matches = _matching_games(games, last.get('question') or '')
    if matches and day:
        matches = [row for row in matches if _game_day(row) == day]
        if not matches:
            return _reply(f'No matching game is saved for {day} ET. Check the team or date.', [], now)
    if len(matches) > 1:
        options = [f"{g['away']} at {g['home']} ({_game_day(g)} ET)" for g in matches[:4]]
        return _reply('Which game do you mean? Give the opponent or date (YYYY-MM-DD). '
                      + ' · '.join(options), [], now, needsMatchup=True)
    mentioned = matches[0] if matches else None
    if not mentioned and history and re.search(
            r'\b(they|their|that|this|those|same|it|why|more|follow up)\b|'
            r'\bwhat about (the )?(injuries|line|odds|weather|spread|total|price|availability)\b', lowered):
        # Resolve follow-ups to a previous identified game, not to previous
        # answers as evidence. Current saved research remains authoritative.
        for turn in reversed(history):
            if (turn.get('reply') or {}).get('needsMatchup'):
                return _reply('Please specify the team and date before continuing.', [], now)
            prior = (turn.get('reply') or {}).get('game') or {}
            if prior.get('eventId') and prior.get('league'):
                mentioned = next((g for g in games if g.get('eventId') == prior['eventId'] and g.get('league') == prior['league']), None)
                if not mentioned or (day and _game_day(mentioned) != day):
                    return _reply('That game is unavailable for this slate. Name a team and date to check another game.', [], now)
                break
    if mentioned:
        return _answer_for_game(mentioned, text, now, transport, history)
    if games and re.search(r'\b(what about|latest on|vs|versus|line for|spread for)\b', lowered):
        return _reply('I could not identify a saved matchup. Give the team, opponent and date.', [], now)
    if re.search(r'why this side|this side', lowered) and not mentioned:
        return _reply('Name a saved matchup so Juju can explain that frozen offer. A slate-wide answer would invent a side.',
                      [], now)
    if not games:
        return _reply('No frozen pregame decisions are saved right now. Missing coverage is not a quiet slate or a pass.',
                      [], now, board=board)
    citations = []
    if day:
        games = [g for g in games if _game_day(g) == day]
        if not games:
            return _reply(f'No matching games are saved for {day} ET.', [], now)
    lines = ['Saved matchups:']
    for row in games[:8]:
        claim = _offer_text(row) or _schedule_text(row)
        lines.append(f"{row['away']} at {row['home']}: {claim}")
        if row.get('sourceUrl'):
            citations.append({'claim': f"{row['away']} at {row['home']}", 'sourceUrl': row['sourceUrl'],
                              'observedAt': row.get('savedAt')})
    return _reply(' '.join(lines), citations, now, board={'count': len(games)})


def _offer_text(row):
    offer = row.get('featuredOffer') or {}
    if (row.get('scheduleOnly') or not offer.get('selection') or not offer.get('bookKey')
            or offer.get('line') is None or offer.get('odds') is None):
        return None
    return (f"Exact saved offer: {offer['selection']} {offer['line']} ({offer['odds']}) "
            f"at {offer['bookKey']}.")


def _schedule_text(row):
    start = timestamp(row.get('kickoff'))
    when = start.astimezone(ET).strftime('%b %d, %Y at %I:%M %p ET') if start else 'time unconfirmed'
    source = row.get('scheduleSource') or 'Saved schedule'
    return f"{source} · {when}. No verified offer is available. This game has not been evaluated."


def _answer_for_game(row, text, now, transport, history):
    # Schedule records can lack both a market snapshot and a public source URL.
    # Never run the market reasoner or the optional model against these records.
    if not _offer_text(row):
        citations = []
        if row.get('sourceUrl'):
            citations.append({'claim': 'Scheduled matchup', 'sourceUrl': row['sourceUrl'],
                              'observedAt': row.get('savedAt')})
        return _reply(f"{row['away']} at {row['home']} · {_schedule_text(row)}", citations, now,
                      game={'eventId': row['eventId'], 'league': row['league'],
                            'decisionKey': row.get('decisionKey')}, demoFixtures=bool(row.get('sample')))
    return _maybe_llm(row, text, now, transport, history) or _game_answer(row, text, now)


def _game_answer(row, question, now):
    packet = frozen_packet(row)
    reasoning = row.get('reasoning') or brief(row)
    thesis = row.get('thesis') or (row.get('researchTrace') or {}).get('thesis') or {}
    market = row.get('marketAnalysis') or (row.get('researchTrace') or {}).get('market') or {}
    stance = row.get('researchStance') or {}
    lowered = question.lower()
    citations = list(reasoning.get('citations') or [])
    if match := LINE_ASK.search(question):
        hypothetical = float(match.group(1))
        stress = scenario_stress(row, thesis, hypothetical)
        text = (f"{stress['detail']} Current forecast status: {row.get('verdictLabel') or 'NOT_EVALUATED'}. "
                'The internal research stance is not a public pick.')
    elif re.search(r'why did you pass|why pass|why.*pass', lowered):
        text = (f"Forecast status: {row.get('verdictLabel') or 'NOT_EVALUATED'}. "
                f"Research limitation: {_reason(stance.get('reason'))}. "
                f"{thesis.get('bear') or reasoning.get('countercase')} Public picks stay gated.")
    elif re.search(r'line history|line move|steam|book comparison|books?', lowered):
        text = _market_text(row, market)
    elif re.search(r'bull|bear|devil|invalidat', lowered):
        triggers = '; '.join(t.get('condition', '') for t in thesis.get('invalidationTriggers') or [])
        text = (f"Bull: {thesis.get('bull') or reasoning.get('thesis')} "
                f"Bear: {thesis.get('bear') or reasoning.get('countercase')} "
                f"Devil's advocate: {thesis.get('devilsAdvocate') or ''} "
                f"Invalidation: {triggers}")
    elif re.search(r'sizing|kelly|units|bankroll', lowered):
        sizing = row.get('sizing') or {}
        text = (f"Suggested research size is {sizing.get('units', 0)} units. "
                f"{sizing.get('detail') or sizing.get('note') or 'Uncalibrated edge sizes to zero.'}")
    elif re.search(r'what if|sit|out|questionable|injur|availability|missing', lowered):
        follow = row.get('nextCheck') or {}
        text = (f"Open follow-up: {follow.get('detail') or 'No unresolved official question is stored.'} "
                'Juju will not invent a lineup or a new price for a hypothetical sit.')
        if follow.get('sourceUrl'):
            citations.append({'claim': 'Follow-up resolution', 'sourceUrl': follow['sourceUrl'],
                              'observedAt': follow.get('resolvedAt')})
    elif re.search(r'why|this side|thesis|case', lowered):
        text = f"{reasoning['thesis']} Countercase: {reasoning['countercase']}"
        if thesis.get('bull'):
            text = f"{thesis['bull']} Bear: {thesis.get('bear')}"
    else:
        text = (f"{row['away']} at {row['home']} · {row['verdictLabel']}. "
                f"{_offer_text(row) or 'No verified offer is available.'} {reasoning['thesis']}")
    sources = [c for c in citations if c.get('sourceUrl')]
    if not sources and row.get('sourceUrl'):
        sources = [{'claim': 'Frozen market snapshot', 'sourceUrl': row['sourceUrl'], 'observedAt': row.get('savedAt')}]
    return _reply(text, sources, now, game={'eventId': row['eventId'], 'league': row['league'],
                                            'decisionKey': row['decisionKey']},
                  reasoning=reasoning, packetKeys=sorted(packet.keys()),
                  stance=stance, market=market)


def _market_text(row, market):
    if market.get('state') != 'observed':
        return 'No verified saved quotes are available for a line-history comparison. Missing prices are not invented.'
    consensus = market.get('consensus') or {}
    best = market.get('bestPrice') or {}
    steam = market.get('steam') or {}
    keys = market.get('keyNumbers') or {}
    books = ', '.join(sorted((market.get('books') or {}).keys())) or 'none'
    return (f"First saved consensus {consensus.get('firstSavedLine')} vs current {consensus.get('currentLine')} "
            f"for {market.get('selection')}. Books: {books}. Best saved price: {best.get('bookKey')} "
            f"{best.get('line')} ({best.get('odds')}). Steam detected: {steam.get('detected')}. "
            f"Key numbers crossed: {keys.get('crossed')}. First saved is not claimed as the true opener. "
            f"{(market.get('reverseLineMovement') or {}).get('detail')}")


def _maybe_llm(row, question, now, transport, history=None):
    if not llm_configured() and transport is None:
        return None
    packet = {
        **frozen_packet(row),
        'question': question,
        'priorQuestionsForContextOnly': [t.get('question', '')[:500] for t in (history or [])[-4:]],
        'researchTrace': row.get('researchTrace'),
        'thesis': row.get('thesis'),
        'marketAnalysis': row.get('marketAnalysis'),
        'sizing': row.get('sizing'),
        'lessons': row.get('lessons'),
    }
    try:
        raw = (transport or _complete)(packet)
        parsed = raw if isinstance(raw, dict) else json.loads(raw)
        text = parsed.get('answer')
        citations = parsed.get('citations') or []
        if not isinstance(text, str) or not text.strip() or not isinstance(citations, list) or not citations:
            return None
        if re.search(r'\b(\d{1,2}(?:\.\d+)?)\s*%|\block\b|\bmust bet\b', text, re.I):
            return None
        allowed = {c.get('sourceUrl') for c in (row.get('reasoning') or {}).get('citations') or []}
        if row.get('sourceUrl'):
            allowed.add(row['sourceUrl'])
        cleaned = []
        for cite in citations:
            if not isinstance(cite, dict) or cite.get('sourceUrl') not in allowed:
                return None
            cleaned.append({'claim': str(cite.get('claim') or 'cited claim'),
                            'sourceUrl': cite['sourceUrl'],
                            'observedAt': cite.get('observedAt') or row.get('savedAt')})
        return _reply(text.strip(), cleaned, now, mode='llm',
                      game={'eventId': row['eventId'], 'league': row['league']})
    except (ValueError, TypeError, OSError, KeyError, json.JSONDecodeError):
        return None


def _complete(packet):
    raise ValueError('Paid LLM calls are held pending budget reconciliation.')


def _performance_answer(db, lowered, now):
    league = 'nba' if 'nba' in lowered else 'ncaab' if 'college' in lowered or 'cbb' in lowered else 'nfl' if 'nfl' in lowered else None
    leagues = [league] if league else list(LEAGUES)
    parts, citations = [], []
    for name in leagues:
        stats = league_performance(db, name, now)
        rate = stats['coverRateExcludingPush']
        rate_text = 'no decided covers yet' if rate is None else f"{rate:.1%} covers excluding pushes"
        clv = 'CLV not yet recorded' if stats['meanClv'] is None else f"mean CLV {stats['meanClv']:+.3f}"
        parts.append(f"{name.upper()}: {stats['gradedOffers']} graded offers, {rate_text}, {clv}.")
        if 'dog' in lowered or 'underdog' in lowered:
            dogs = (stats.get('byBetType') or {}).get('underdog') or {}
            parts.append(f"{name.upper()} underdogs: {dogs.get('covers', 0)} covers, {dogs.get('losses', 0)} losses, {dogs.get('pushes', 0)} pushes.")
    parts.append('These are graded research results, not a published betting record.')
    return _reply(' '.join(parts), citations, now)


def _game_day(row):
    start = timestamp(row.get('kickoff'))
    return start.astimezone(ET).date().isoformat() if start else 'date unknown'


def _requested_day(text, now):
    if match := re.search(r'\b\d{4}-\d{2}-\d{2}\b', text):
        return match.group()
    if match := re.search(r'\b(today|tonight|tomorrow)\b', text):
        today = now.astimezone(ET).date()
        return (today + timedelta(days=int(match.group() == 'tomorrow'))).isoformat()
    return None


def _missing_pair(now):
    return _reply('I could not match both teams to the same saved game. Check the opponents and date.',
                  [], now, needsMatchup=True)


def _opponents(text, games):
    # Avoid interpreting time, book and venue phrases ("at 7", "at home")
    # as opponents. Only use explicit matchup separators.
    parts = re.split(r'\b(?:vs|versus)\b\.?|@|\bagainst\b(?!\s+(?:the\s+)?spread\b)', text, flags=re.I)
    if len(parts) > 1:
        return parts
    # Treat "at" as a matchup only after a team name and before a candidate
    # opponent. Preserve ordinary questions about time, venue or sportsbook.
    parts = re.split(r'\bat\b', text, maxsplit=1, flags=re.I)
    if len(parts) == 2 and re.match(r'\s*[a-z]', parts[1], flags=re.I):
        from .odds_config import BOOK_NAMES
        suffix = parts[1].strip().lower().removeprefix('the ')
        if suffix.startswith(('home', 'moment', 'half', *[book.lower() for book in BOOK_NAMES.values()])):
            return None
        names = {row[side] for row in games for side in ('home', 'away') if row.get(side)}
        if _team_candidates(names, parts[0], True):
            return parts
    return None


def _team_candidates(names, part, left):
    """Require the team next to the separator. Avoid partial city/nickname matches."""
    tokens = re.findall(r'\w+', part.lower())
    if not left and tokens[:1] == ['the']:
        tokens = tokens[1:]
    if not tokens:
        return set()
    # Full names can be embedded in a question. For shorter aliases require a
    # query boundary so "Dallas Cowboys" cannot resolve to Dallas Mavericks.
    before = {'the', 'about', 'for', 'on', 'why', 'is', 'are', 'of', 'and', 'how', 'in'}
    after = {'on', 'at', 'today', 'tonight', 'tomorrow', 'game', 'line', 'spread',
             'injuries', 'matchup', 'odds', 'total', 'news', 'preview', 'analysis'}
    matches = set()
    for name in names:
        words = re.findall(r'\w+', name.lower())
        if not words:
            continue
        for alias in (words, words[-1:], words[:-1]):
            n = len(alias)
            if not n or (tokens[-n:] if left else tokens[:n]) != alias:
                continue
            if n == len(tokens) or alias == words:
                matches.add(name)
            elif left and tokens[-n-1] in before:
                matches.add(name)
            elif not left and (tokens[n] in after or tokens[n].isdigit()):
                matches.add(name)
    return matches


def _matching_games(games, text):
    """Compare the whole slate before choosing a team. Never break ties by feed order."""
    pair = _opponents(text, games)
    if pair:
        if len(pair) != 2:
            return []
        teams = {row[side] for row in games for side in ('home', 'away') if row.get(side)}
        left = _team_candidates(teams, pair[0], True)
        right = _team_candidates(teams, pair[1], False)
        return [row for row in games if
                (row.get('home') in left and row.get('away') in right)
                or (row.get('away') in left and row.get('home') in right)]
    words = re.findall(r'\w+', text.lower())
    query = ' ' + ' '.join(words) + ' '
    tokens = {word for word in words if len(word) >= 3 and word not in {'the', 'and', 'for'}}
    matches = []
    best = (0, 0, 0)
    for row in games:
        teams = [re.findall(r'\w+', (row.get(side) or '').lower()) for side in ('home', 'away')]
        full = sum(bool(team) and ' ' + ' '.join(team) + ' ' in query for team in teams)
        overlap = tokens.intersection(teams[0] + teams[1])
        # A city alone can name several teams. Require a distinctive word,
        # a multi-word location or a complete team name.
        if not full and not any(len(w) >= 4 for w in overlap) and len(overlap) < 2:
            continue
        nickname = sum(bool(team) and team[-1] in tokens for team in teams)
        score = (full, nickname, len(overlap))
        if score > best:
            matches, best = [], score
        if score == best:
            matches.append(row)
    # Even a unique city match can be the wrong sport when a league is absent.
    # Never turn "New York Knicks" into a Giants answer on an NFL-only slate.
    if len(matches) == 1 and not any(best[:2]):
        return []
    return matches


def _reason(code):
    return {
        'critical_matchup_evidence_missing': 'critical matchup evidence is still missing',
        'unresolved_follow_up': 'an official follow-up is still open',
        'market_unverified': 'the saved market could not be verified',
        'line_moved_through_value': 'the line moved through the earlier research number',
        'shadow_lean_cleared_unpublished_guard': 'an unpublished shadow lean cleared the research guard',
        'price_did_not_clear_test_guard': 'the saved price did not clear the unpublished test guard',
        'coverage_gaps_remain': 'coverage gaps remain',
        'no_validated_cover_probability': 'no validated cover probability is published',
    }.get(code or '', code or 'no validated edge is published')


def _reply(text, citations, now, **extra):
    return {
        'answer': text, 'citations': citations, 'generatedAt': now.isoformat(),
        'recommendationsEnabled': False, 'demoFixtures': bool(extra.pop('demoFixtures', False)), **extra,
    }
