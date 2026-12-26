"""Live web research via the OpenAI Responses API. Cached per game; never crashes the slate."""
from datetime import timedelta
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .llm_key import llm_api_key
from .providers import timestamp

RESEARCH_PROVIDER = 'web-research'
CACHE_TTL = timedelta(hours=3)
LINE_MOVE = 0.5
WINDOW = timedelta(hours=36)
MAX_GAMES = 6
FALLBACK_MODELS = ('gpt-4.1-mini', 'gpt-4o-mini')


def research_model():
    return (os.getenv('JUJU_RESEARCH_MODEL') or 'gpt-4.1-mini').strip() or 'gpt-4.1-mini'


def research_configured():
    return bool(llm_api_key())


def https_url(value):
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value.strip())
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value.strip()


def unavailable(reason):
    return {
        'state': 'unavailable',
        'reason': reason,
        'injuries': [],
        'situational': [],
        'matchup': [],
        'marketCheck': {'pricedIn': None, 'detail': 'Live web research is unavailable.'},
        'sources': [],
        'summary': 'Live web research is unavailable.',
    }


def _extract_text(payload):
    if isinstance(payload.get('output_text'), str) and payload['output_text'].strip():
        return payload['output_text']
    chunks = []
    for item in payload.get('output') or []:
        if not isinstance(item, dict):
            continue
        for part in item.get('content') or []:
            if isinstance(part, dict) and isinstance(part.get('text'), str):
                chunks.append(part['text'])
    return '\n'.join(chunks)


def _citations(payload):
    urls = []
    for item in payload.get('output') or []:
        if not isinstance(item, dict):
            continue
        for part in item.get('content') or []:
            if not isinstance(part, dict):
                continue
            for note in part.get('annotations') or []:
                if isinstance(note, dict):
                    url = https_url(note.get('url'))
                    if url:
                        urls.append(url)
    return list(dict.fromkeys(urls))


def _parse_research(text, citations):
    raw = (text or '').strip()
    if raw.startswith('```'):
        raw = raw.strip('`')
        raw = raw.split('\n', 1)[-1]
    start, end = raw.find('{'), raw.rfind('}')
    if start < 0 or end <= start:
        raise ValueError('Research response was not JSON.')
    data = json.loads(raw[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError('Research response was not an object.')
    # Only accept URLs actually returned by the web-search tool, not URLs
    # written by the language model. This checks provenance, not entailment.
    sources = list(dict.fromkeys(url for url in citations if https_url(url)))
    if not sources:
        return unavailable('no_retrieved_sources')
    allowed = set(sources)
    def cited_rows(key):
        rows = data.get(key)
        return [r for r in rows if isinstance(r, dict)
                and isinstance(r.get('detail'), str) and r.get('detail').strip()
                and r.get('sourceUrl') in allowed] if isinstance(rows, list) else []
    market = data.get('marketCheck') if isinstance(data.get('marketCheck'), dict) else {}
    return {
        'state': 'live',
        'reason': 'openai_web_search',
        'injuries': cited_rows('injuries'),
        'situational': cited_rows('situational'),
        'matchup': cited_rows('matchup'),
        'marketCheck': {
            'pricedIn': market.get('pricedIn') if isinstance(market.get('pricedIn'), bool) else None,
            'detail': str(market.get('detail') or 'No market-pricing note was returned.'),
        },
        'sources': list(dict.fromkeys(sources))[:12],
        'summary': str(data.get('summary') or 'Live web research returned no summary.'),
        'verification': 'ai_summary_not_independently_verified',
        'supportsSide': data.get('supportsSide') if data.get('supportsSide') in {'home', 'away', 'over', 'under', 'none'} else 'none',
    }


def _prompt(game):
    return (
        'Research this upcoming game and return ONLY JSON with keys '
        'summary, injuries, situational, matchup, marketCheck, sources, supportsSide. '
        'injuries, situational, and matchup are arrays of objects with detail and sourceUrl. '
        'marketCheck is {pricedIn: boolean|null, detail: string}. '
        'sources is an array of https URLs you actually used. '
        'supportsSide is home, away, over, under, or none. '
        'Cover injuries and lineup status, rest and travel spots, efficiency or weather, '
        'and whether the current line already prices in the news. '
        'Do not invent a player status or a price. If a fact is unverified, omit it.\n'
        f"League: {game.get('league')}\n"
        f"Away: {game.get('away')}\n"
        f"Home: {game.get('home')}\n"
        f"Kickoff: {game.get('kickoff')}\n"
        f"Saved spread: {game.get('line')}\n"
    )


def call_openai(game, transport=None):
    key = llm_api_key()
    if not key:
        return unavailable('openai_key_unset')
    models = [research_model()]
    for model in FALLBACK_MODELS:
        if model not in models:
            models.append(model)
    last_error = 'openai_request_failed'
    for model in models:
        body = json.dumps({
            'model': model,
            'tools': [{'type': 'web_search'}],
            'input': _prompt(game),
        }).encode()
        try:
            payload = (transport or _post)(body, key)
        except HTTPError as exc:
            last_error = 'openai_rate_limited' if exc.code == 429 else f'openai_http_{exc.code}'
            if exc.code in {400, 404}:
                continue
            return unavailable(last_error)
        except (URLError, TimeoutError, OSError, ValueError):
            return unavailable('openai_request_failed')
        try:
            parsed = _parse_research(_extract_text(payload), _citations(payload))
        except (ValueError, TypeError, json.JSONDecodeError):
            return unavailable('openai_response_unreadable')
        parsed['model'] = model
        return parsed
    return unavailable(last_error)


def _post(body, key):
    request = Request(
        'https://api.openai.com/v1/responses',
        data=body,
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
        method='POST',
    )
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode())
    if not isinstance(payload, dict):
        raise ValueError('Unexpected research response.')
    return payload


def cached_research(db, league, event_id):
    latest = db.latest(RESEARCH_PROVIDER, f'{league}:{event_id}')
    return latest['data'] if latest else None


def matches_game(saved, game):
    return bool(saved and all(saved.get(k) == game.get(k) and game.get(k)
                              for k in ('league', 'eventId', 'home', 'away'))
                and timestamp(saved.get('kickoff')) is not None
                and timestamp(saved.get('kickoff')) == timestamp(game.get('kickoff')))


def needs_refresh(saved, now, line=None):
    if not saved or saved.get('state') != 'live':
        return True
    captured = timestamp(saved.get('researchedAt'))
    if not captured or not timedelta(0) <= now - captured <= CACHE_TTL:
        return True
    previous = saved.get('line')
    if isinstance(line, (int, float)) and isinstance(previous, (int, float)) and abs(line - previous) >= LINE_MOVE:
        return True
    return False


def research_game(db, game, now, transport=None, force=False):
    league, event_id = game.get('league'), game.get('eventId')
    saved = cached_research(db, league, event_id)
    if matches_game(saved, game) and saved.get('verification') and not force and not needs_refresh(saved, now, game.get('line')):
        return saved
    if not research_configured():
        result = unavailable('openai_key_unset')
    else:
        result = call_openai(game, transport=transport)
    result = {**result, **{k: game.get(k) for k in ('league', 'eventId', 'home', 'away', 'kickoff', 'line')},
              'researchedAt': now.isoformat()}
    db.save(RESEARCH_PROVIDER, f'{league}:{event_id}', result, now)
    return result


def refresh_slate_research(db, games, now, transport=None):
    """Research a short list of upcoming games. Failures stay local to each game."""
    ranked = []
    for game in games or []:
        tip = timestamp(game.get('kickoff'))
        if game.get('sample') or not tip or tip <= now or tip - now > WINDOW:
            continue
        saved = cached_research(db, game.get('league'), game.get('eventId'))
        if matches_game(saved, game):
            observed = timestamp(saved.get('researchedAt'))
            if saved.get('verification') and not needs_refresh(saved, now, game.get('line')):
                continue
            if saved.get('state') == 'unavailable' and observed and timedelta(0) <= now - observed < timedelta(minutes=15):
                continue
        ranked.append(game)
    ranked.sort(key=lambda row: (
        0 if row.get('materialMove') else 1,
        -(abs(row.get('edge') or 0)),
        row.get('kickoff') or '',
    ))
    selected = ranked[:MAX_GAMES]
    if not selected:
        return []
    from concurrent.futures import ThreadPoolExecutor, as_completed
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(research_game, db, game, now, transport): game for game in selected}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception:
                failed = unavailable('research_failed')
                game = futures[future]
                failed = {**failed, **{k: game.get(k) for k in ('league', 'eventId', 'home', 'away', 'kickoff', 'line')},
                          'researchedAt': now.isoformat()}
                try:
                    db.save(RESEARCH_PROVIDER, f"{game.get('league')}:{game.get('eventId')}", failed, now)
                except Exception:
                    pass
                results.append(failed)
    return results
