"""Fixed alternative, never changes side selection or the live margin."""
from math import erf, sqrt

from .basketball_shadow_margin import CONFIG
from .model_experiments import verified_comparison
from .pregame_features import numeric, verified_packet

VERSION = 'pace-adjusted-net-v1'


def probability(league, values, site, home_side, line):
    """Use the same margin cap, prior blend and dispersion as the control."""
    if league not in CONFIG or site not in ('neutral','home') or not numeric(line,-60,60) or line % .5:
        return None
    net, pace = values['opponentAdjustedNet'], values['pace']
    if not all(numeric(net[s],-100,100) and numeric(pace[s],30,150) for s in ('home','away')):
        return None
    _,_,_,advantage,sigma = CONFIG[league]
    expected = (net['home']-net['away'])*(pace['home']+pace['away'])/200
    expected += advantage if site=='home' else 0
    residual = (expected if home_side else -expected) + line
    delta = max(-3.,min(3.,.25*residual))
    half = .5 if line % 1 == 0 else 0
    def tail(shift):
        return .5*(1+erf((shift-half)/(sigma*sqrt(2))))
    win, loss = tail(delta), tail(-delta)
    return win/(win+loss)


def trial(row, now):
    try:
        proof = verified_comparison(row, now)
        packet = verified_packet(row, now)
        if not proof or not packet or row['neutralSite']['status'] != 'verified':
            return None
        eff = packet['factors']['efficiency']
        offer = proof['offer']
        if (eff['status'] != 'available' or offer['selection'] not in (row['home'],row['away'])
                or offer['capturedAt'] != packet['asOf']):
            return None
        p = probability(row['league'],eff['values'],row['neutralSite']['site'],
                        offer['selection']==row['home'],offer['line'])
        if p is not None:
            return dict(version=VERSION, cover=p, packetDigest=packet['digest'],
                        comparisonDigest=proof['digest'], recommendationsEnabled=False)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
        return None


def scores(pairs, *, retrospective=False):
    """Keep reconstructed alternatives strictly separate from pregame trials."""
    rows = []
    for row, frozen, grade in pairs:
        saved = row.get('possessionTrial')
        if grade['settlement'] not in ('cover','loss'):
            continue
        if retrospective:
            if 'possessionTrial' in row:
                continue  # Never reconstruct a missing or corrupted saved value.
            from .providers import timestamp
            site = row.get('neutralSite') or {}
            at = timestamp(site.get('observedAt')) if isinstance(site, dict) else None
            if not at or at > frozen:
                continue
            saved = trial(row, frozen)
            if not saved or at > timestamp(row['pregameFeatures']['asOf']):
                continue
        elif not saved or saved != trial(row, frozen):
            continue
        comparison = row['modelComparison']
        if any(grade.get(k)!=v for k,v in comparison['offer'].items()):
            continue
        y = int(grade['settlement']=='cover')
        rows.append([(p-y)**2 for p in (saved['cover'],comparison['primaryProbability'],
                                       comparison['marketProbability'])])
    result = dict(version=VERSION, games=len(rows), promotionEligible=False)
    if retrospective:
        result['retrospective'] = True
    if rows:
        result.update({k:sum(v)/len(rows) for k,v in zip(
            ('trialBrier','currentBrier','marketBrier'),zip(*rows))})
    return result
