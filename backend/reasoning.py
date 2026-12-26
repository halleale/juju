"""Grounded pregame reasoning. Reads frozen evidence only; never invents prices, injuries, or probabilities."""
from datetime import datetime, timezone
import json
import os
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .agent_writeup import narrative
from .llm_key import llm_api_key

PROMPT_VERSION = 'juju-reason-v2'
LINE_RE = re.compile(r'(?<![\w.])([+-]?\d+(?:\.\d+)?)')
ODDS_RE = re.compile(r'(?<![\w])([+-]\d{3,4})(?![\w])')


def llm_configured():
    return bool(llm_api_key())


def frozen_packet(row):
    """Build the only evidence the reasoner is allowed to see."""
    offers = [{k: offer.get(k) for k in ('bookKey', 'selection', 'line', 'odds', 'capturedAt', 'providerUpdatedAt')}
              for offer in row.get('offers', [])]
    evidence = []
    for item in row.get('evidence', []):
        evidence.append({k: item.get(k) for k in
                         ('kind', 'team', 'player', 'status', 'position', 'detail', 'sourceUrl', 'checkedAt', 'observedAt')
                         if item.get(k) is not None})
    sources = _sources(row)
    return {
        'decisionKey': row.get('decisionKey'), 'league': row.get('league'),
        'eventId': row.get('eventId'), 'home': row.get('home'), 'away': row.get('away'),
        'kickoff': row.get('kickoff'), 'savedAt': row.get('savedAt'),
        'offers': offers, 'evidence': evidence, 'moves': row.get('moves') or [],
        'gaps': row.get('gaps') or [], 'writeup': row.get('writeup') or narrative(row),
        'nextCheck': row.get('nextCheck'), 'basketballResearch': row.get('basketballResearch'),
        'collegeNote': row.get('collegeNote'), 'sources': sources,
        'coverProbability': None, 'recommendationsEnabled': False,
    }


def brief(row, transport=None):
    packet = frozen_packet(row)
    fallback = deterministic(packet)
    if not llm_configured():
        return fallback
    try:
        raw = (transport or _complete)(packet)
        parsed = raw if isinstance(raw, dict) else json.loads(raw)
        checked = validate(parsed, packet)
        if checked:
            return checked
    except (ValueError, TypeError, OSError, KeyError, json.JSONDecodeError):
        pass
    return {**fallback, 'fallbackReason': 'llm_output_rejected_or_unavailable'}


def deterministic(packet):
    writeup = packet.get('writeup') or []
    thesis = next((b['text'] for b in writeup if b.get('title') in {'What changed', 'What’s missing'}), None)
    if not thesis:
        thesis = (f"{packet['away']} at {packet['home']} is research-only. "
                  'No validated cover probability is published.')
    counters = [b['text'] for b in writeup if 'could change' in b.get('title', '').lower() or b.get('title') == 'What’s missing']
    counter = counters[0] if counters else 'The strongest countercase is that verified matchup evidence is incomplete.'
    if packet.get('offers'):
        counter = (counter + ' The opposing saved price is the market’s current alternative, not proof that the other side is the better read.')
    invalidator = (packet.get('nextCheck') or {}).get('detail') or 'A verified injury, lineup, or exact-line change would require a new read.'
    citations = [{'claim': block['title'], 'sourceUrl': url, 'observedAt': packet.get('savedAt')}
                 for block in writeup for url in block.get('sources') or [] if _https(url)]
    if not citations:
        citations = [{'claim': 'Saved market offer', 'sourceUrl': url, 'observedAt': packet.get('savedAt')}
                     for url in packet.get('sources') or [] if _https(url)]
    return {
        'mode': 'deterministic', 'promptVersion': PROMPT_VERSION,
        'thesis': thesis, 'countercase': counter, 'invalidators': [invalidator],
        'citations': citations, 'recommendationsEnabled': False, 'coverProbability': None,
        'generatedAt': datetime.now(timezone.utc).isoformat(),
    }


def validate(payload, packet):
    if not isinstance(payload, dict):
        return None
    thesis, counter = payload.get('thesis'), payload.get('countercase')
    invalidators, citations = payload.get('invalidators'), payload.get('citations')
    if not all(isinstance(v, str) and v.strip() for v in (thesis, counter)):
        return None
    if not isinstance(invalidators, list) or not invalidators or not all(isinstance(v, str) and v.strip() for v in invalidators):
        return None
    if not isinstance(citations, list) or not citations:
        return None
    # The writer can select approved source-backed excerpts, not introduce new facts.
    # A bare URL or a number appearing elsewhere is not evidence for a claim.
    approved = {}
    for entry in packet.get('evidence') or []:
        url, detail = entry.get('sourceUrl'), entry.get('detail')
        if _https(url) and isinstance(detail, str) and detail.strip():
            approved.setdefault(url, set()).add(detail.strip())
    for block in packet.get('writeup') or []:
        detail = block.get('text')
        if isinstance(detail, str) and detail.strip():
            for url in block.get('sources') or []:
                if _https(url):
                    approved.setdefault(url, set()).add(detail.strip())
    cleaned = []
    for cite in citations:
        if not isinstance(cite, dict):
            return None
        claim, url = cite.get('claim'), cite.get('sourceUrl')
        if not isinstance(claim, str) or not isinstance(url, str) or claim.strip() not in approved.get(url, set()):
            return None
        cleaned.append({'claim': claim.strip(), 'sourceUrl': url, 'observedAt': packet.get('savedAt')})
    supported = {c['claim'] for c in cleaned}
    if any(v.strip() not in supported for v in (thesis, counter, *invalidators)):
        return None
    if re.search(r'\b(\d{1,2}(?:\.\d+)?)\s*%|\bcover probability\b|\block\b|\bmust bet\b', ' '.join([thesis, counter, *invalidators]), re.I):
        return None
    return {
        'mode': 'llm', 'promptVersion': PROMPT_VERSION, 'thesis': thesis.strip(),
        'countercase': counter.strip(), 'invalidators': [v.strip() for v in invalidators],
        'citations': cleaned, 'recommendationsEnabled': False, 'coverProbability': None,
        'generatedAt': datetime.now(timezone.utc).isoformat(),
    }


def _numbers_grounded(text, packet):
    allowed = set()
    for offer in packet.get('offers') or []:
        if offer.get('line') is not None:
            allowed.add(_norm(offer['line']))
            allowed.add(_norm(-offer['line'] if isinstance(offer['line'], (int, float)) else offer['line']))
        if offer.get('odds') is not None:
            allowed.add(_norm(offer['odds']))
    for move in packet.get('moves') or []:
        for key in ('fromLine', 'toLine', 'fromOdds', 'toOdds'):
            if move.get(key) is not None:
                allowed.add(_norm(move[key]))
    mentioned_odds = {_norm(m) for m in ODDS_RE.findall(text)}
    if mentioned_odds - allowed:
        return False
    mentioned_lines = {_norm(m) for m in LINE_RE.findall(text)}
    suspicious = {n for n in mentioned_lines if abs(float(n)) <= 60 and ('.5' in n or n.startswith(('+', '-')))}
    return not (suspicious - allowed)


def _complete(packet):
    key = llm_api_key()
    base = os.getenv('JUJU_LLM_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    model = os.getenv('JUJU_LLM_MODEL', 'gpt-4o-mini')
    body = json.dumps({
        'model': model, 'temperature': 0,
        'response_format': {'type': 'json_object'},
        'messages': [
            {'role': 'system', 'content': (
                'You are Juju, a research writer. Use ONLY the frozen JSON evidence. '
                'Never invent lines, prices, injuries, probabilities, or picks. '
                'Return JSON with thesis, countercase, invalidators (array of strings), '
                'and citations (array of {claim, sourceUrl}). Select exact, complete text excerpts from the packet evidence.detail or writeup.text, without paraphrasing. Each output field must equal a cited excerpt. Use the source URL attached to that excerpt.')},
            {'role': 'user', 'content': json.dumps(packet, default=str)},
        ],
    }).encode()
    req = Request(base + '/chat/completions', data=body, method='POST',
                  headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
    with urlopen(req, timeout=30) as response:
        payload = json.loads(response.read().decode())
    return payload['choices'][0]['message']['content']


def _sources(row):
    urls = []
    if row.get('sourceUrl'):
        urls.append(row['sourceUrl'])
    for item in row.get('evidence') or []:
        for key in ('sourceUrl', 'url', 'scheduleUrl'):
            if item.get(key):
                urls.append(item[key])
    for block in row.get('writeup') or []:
        urls.extend(block.get('sources') or [])
    research = row.get('basketballResearch') or {}
    for part in research.values():
        if isinstance(part, dict) and part.get('sourceUrl'):
            urls.append(part['sourceUrl'])
    return list(dict.fromkeys(url for url in urls if _https(url)))


def _https(url):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def _norm(value):
    number = float(value)
    return str(int(number)) if number == int(number) else str(number)
