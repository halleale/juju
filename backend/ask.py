"""Grounded Ask Juju answers from frozen research, snapshots, and graded history."""
import re

from .performance import league_performance
from .providers import timestamp
from .reasoning import brief, frozen_packet
from .research_view import LEAGUES, game, slate
from .store import utcnow


def answer(db, question, league=None, event_id=None, now=None):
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
        return _game_answer(row, text, now)
    if re.search(r'\b(how has|record|done on|performance|clv|calibrat)', lowered):
        return _performance_answer(db, lowered, now)
    board = slate(db, league if league in LEAGUES else None, now)
    games = [g for group in board['leagues'].values() for g in group['games']]
    mentioned = _match_game(games, lowered)
    if mentioned:
        return _game_answer(mentioned, text, now)
    if re.search(r'why this side|this side', lowered) and not mentioned:
        return _reply('Name a saved matchup so Juju can explain that frozen offer. A slate-wide answer would invent a side.',
                      [], now)
    if not games:
        return _reply('No frozen pregame decisions are saved right now. Missing coverage is not a quiet slate or a pass.',
                      [], now, board=board)
    citations = []
    lines = ['Current frozen research, not demo picks:']
    for row in games[:8]:
        offer = row.get('featuredOffer') or {}
        lines.append(f"{row['away']} at {row['home']}: {row['verdictLabel']}. "
                     f"Saved offer {offer.get('selection', 'n/a')} {offer.get('line', '')} ({offer.get('odds', '')}) "
                     f"at {offer.get('bookKey', 'unlisted book')}.")
        if row.get('sourceUrl'):
            citations.append({'claim': f"{row['away']} at {row['home']} saved offer", 'sourceUrl': row['sourceUrl'],
                              'observedAt': row.get('savedAt')})
    return _reply(' '.join(lines), citations, now, board={'count': len(games)})


def _game_answer(row, question, now):
    packet = frozen_packet(row)
    reasoning = row.get('reasoning') or brief(row)
    lowered = question.lower()
    citations = list(reasoning.get('citations') or [])
    if re.search(r'what if|sit|out|questionable', lowered):
        follow = row.get('nextCheck') or {}
        text = (f"Open follow-up: {follow.get('detail') or 'No unresolved official question is stored.'} "
                'Juju will not invent a lineup or a new price for a hypothetical sit.')
        if follow.get('sourceUrl'):
            citations.append({'claim': 'Follow-up resolution', 'sourceUrl': follow['sourceUrl'],
                              'observedAt': follow.get('resolvedAt')})
    elif re.search(r'why|this side|thesis|case', lowered):
        text = f"{reasoning['thesis']} Countercase: {reasoning['countercase']}"
    else:
        offer = row.get('featuredOffer') or {}
        text = (f"{row['away']} at {row['home']} · {row['verdictLabel']}. "
                f"Exact saved offer: {offer.get('selection')} {offer.get('line')} ({offer.get('odds')}) "
                f"at {offer.get('bookKey')}. {reasoning['thesis']}")
    sources = [c for c in citations if c.get('sourceUrl')]
    if not sources and row.get('sourceUrl'):
        sources = [{'claim': 'Frozen market snapshot', 'sourceUrl': row['sourceUrl'], 'observedAt': row.get('savedAt')}]
    return _reply(text, sources, now, game={'eventId': row['eventId'], 'league': row['league'],
                                            'decisionKey': row['decisionKey']},
                  reasoning=reasoning, packetKeys=sorted(packet.keys()))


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


def _match_game(games, lowered):
    for row in games:
        names = [row.get('home', ''), row.get('away', '')]
        if any(name and name.lower() in lowered for name in names):
            return row
        tokens = [t for name in names for t in name.lower().split() if len(t) > 3]
        if any(token in lowered for token in tokens):
            return row
    return None


def _reply(text, citations, now, **extra):
    return {
        'answer': text, 'citations': citations, 'generatedAt': now.isoformat(),
        'recommendationsEnabled': False, 'demoFixtures': False, **extra,
    }
