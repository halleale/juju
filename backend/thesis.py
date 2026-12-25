"""Structured bull/bear thesis, devil's advocate, and explicit invalidation triggers."""
from .reasoning import brief, frozen_packet


def build_thesis(row, market, depth, stance):
    packet = frozen_packet(row)
    reasoning = row.get('reasoning') or brief(row)
    bull = _bull(row, market, depth, reasoning)
    bear = _bear(row, market, depth, reasoning)
    advocate = _advocate(row, market, depth, stance)
    triggers = invalidation_triggers(row, market, depth, stance)
    return {
        'stance': stance['label'],
        'stanceReason': stance['reason'],
        'bull': bull,
        'bear': bear,
        'devilsAdvocate': advocate,
        'invalidationTriggers': triggers,
        'reasoning': reasoning,
        'citations': reasoning.get('citations') or [],
        'publishPicks': False,
        'recommendationsEnabled': False,
        'packetKeys': sorted(packet.keys()),
    }


def research_stance(row, market, depth, shadow=None, champion=None):
    """Unpublished research stance. Public picks stay gated regardless of PLAY/PASS."""
    champion = champion or {}
    threshold = float(champion.get('passThreshold', 0.02))
    require_sourced = champion.get('requireSourced', True)
    shadow = shadow or row.get('shadow') or {}
    gaps = list(row.get('gaps') or [])
    missing_critical = depth.get('coverage') == 'market_only' or depth.get('missingCount', 0) >= 3
    if require_sourced and missing_critical:
        return _stance('PASS', 'critical_matchup_evidence_missing', threshold)
    if (row.get('nextCheck') or {}).get('status') == 'open' and (row.get('nextCheck') or {}).get('kind') in {
            'confirm_quarterback', 'verify_lineup', 'verify_nba_availability', 'verify_neutral_site'}:
        return _stance('PASS', 'unresolved_follow_up', threshold)
    if market.get('state') != 'observed':
        return _stance('PASS', 'market_unverified', threshold)
    status = shadow.get('status')
    evaluation = shadow.get('evaluation') or {}
    edge = evaluation.get('edge')
    if status == 'test_lean' and (edge is None or edge >= threshold):
        if market.get('materialMove') and market.get('consensus', {}).get('lineMove', 0) < 0:
            return _stance('PASS', 'line_moved_through_value', threshold)
        return _stance('PLAY', 'shadow_lean_cleared_unpublished_guard', threshold)
    if status == 'test_pass':
        return _stance('PASS', shadow.get('reason') or 'price_did_not_clear_test_guard', threshold)
    if gaps:
        return _stance('PASS', 'coverage_gaps_remain', threshold)
    return _stance('PASS', 'no_validated_cover_probability', threshold)


def invalidation_triggers(row, market, depth, stance):
    offer = row.get('featuredOffer') or next((o for o in row.get('offers') or [] if o.get('selection') == row.get('home')), None) or {}
    line = offer.get('line')
    triggers = []
    if isinstance(line, (int, float)):
        worse = line - 1.5 if line < 0 else line + 1.5
        triggers.append({
            'id': 'line_move',
            'flips': f"{stance['label']} -> {'PASS' if stance['label'] == 'PLAY' else 'PLAY'}",
            'condition': f"A verified same-book home line at {worse:+g} or beyond would require a new read.",
            'line': worse,
        })
        keys = (market.get('keyNumbers') or {}).get('sittingOn') or []
        if keys:
            triggers.append({
                'id': 'key_number',
                'flips': 'PLAY <-> PASS',
                'condition': f"Crossing key number {keys[0]:+g} on a verified quote would invalidate the current number.",
                'keyNumber': keys[0],
            })
    flagged = []
    for factor in depth.get('factors') or []:
        flagged.extend((factor.get('values') or {}).get('flagged') or [])
    if flagged:
        player = flagged[0]
        triggers.append({
            'id': 'injury_flip',
            'flips': 'PLAY <-> PASS',
            'condition': (f"If {player.get('player')} ({player.get('team')}) flips from {player.get('status')} "
                          'to the opposite official status, the matchup read is stale.'),
            'player': player.get('player'),
        })
    else:
        triggers.append({
            'id': 'availability_arrives',
            'flips': 'PASS -> recheck',
            'condition': 'The first verified official availability row for a previously uncovered team requires a new read.',
        })
    follow = row.get('nextCheck') or {}
    if follow.get('detail'):
        triggers.append({
            'id': 'next_check',
            'flips': 'recheck',
            'condition': follow['detail'],
        })
    if not triggers:
        triggers.append({
            'id': 'cutoff',
            'flips': 'expire',
            'condition': 'The pregame cutoff passing without a verified update expires this read.',
        })
    return triggers


def scenario_stress(row, thesis, hypothetical_line):
    offer = row.get('featuredOffer') or {}
    current = offer.get('line')
    triggers = thesis.get('invalidationTriggers') or []
    line_trigger = next((t for t in triggers if t.get('id') == 'line_move'), None)
    flipped = False
    detail = 'The hypothetical line is recorded only as a stress test. No new price is invented.'
    if isinstance(current, (int, float)) and isinstance(hypothetical_line, (int, float)) and line_trigger:
        threshold = line_trigger.get('line')
        if isinstance(threshold, (int, float)):
            if current < 0:
                flipped = hypothetical_line <= threshold
            else:
                flipped = hypothetical_line >= threshold
            detail = (f"Saved home line {current:+g}. Hypothetical {hypothetical_line:+g}. "
                      + ('This crosses the stored invalidation trigger.' if flipped
                         else 'This does not cross the stored invalidation trigger.'))
    return {
        'hypotheticalLine': hypothetical_line,
        'savedLine': current,
        'wouldInvalidate': flipped,
        'detail': detail,
        'recommendationsEnabled': False,
    }


def _stance(label, reason, threshold):
    return {
        'label': label, 'reason': reason, 'passThreshold': threshold,
        'publishPicks': False, 'recommendationsEnabled': False,
        'note': 'Research stance only. Public picks stay gated until a league beats the market out of sample.',
    }


def _bull(row, market, depth, reasoning):
    bits = [reasoning.get('thesis') or 'The sourced case is incomplete.']
    if market.get('state') == 'observed':
        consensus = market.get('consensus') or {}
        bits.append(f"Saved consensus moved from {consensus.get('firstSavedLine')} to {consensus.get('currentLine')} "
                    'on verified quotes. First saved is not claimed as the true opener.')
    verified = [f['detail'] for f in depth.get('factors') or [] if f.get('status') == 'verified']
    if verified:
        bits.append(verified[0])
    return ' '.join(bits)


def _bear(row, market, depth, reasoning):
    bits = [reasoning.get('countercase') or 'Verified matchup evidence is incomplete.']
    missing = [f['detail'] for f in depth.get('factors') or [] if f.get('status') != 'verified']
    if missing:
        bits.append(missing[0])
    if market.get('reverseLineMovement', {}).get('detected'):
        bits.append(market['reverseLineMovement']['detail'])
    return ' '.join(bits)


def _advocate(row, market, depth, stance):
    if stance['label'] == 'PLAY':
        return ('Devil\'s advocate: the unpublished lean still depends on a frozen offer and incomplete public information. '
                'A half-point of steam, a late injury flip, or a worse number would erase the research case. '
                'Public picks remain gated.')
    return ('Devil\'s advocate: a PASS can still miss a real discrepancy if later official news or a stale outlier price appears. '
            'That possibility is a reason to re-check, not a reason to invent a pick now.')
