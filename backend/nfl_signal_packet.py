"""One evidence packet for NFL research. Never adjusts the forecast or enables picks."""
from .nfl_market_signals import market_report
from .nfl_qb_scenarios import build_qb_scenario
from .providers import timestamp


def signal_packet(row, *, cutoff, market_snapshots=(), pressure=None, lineup_receipts=(), qb_games=()):
    tip=timestamp(row.get('kickoff'))
    if not tip or not cutoff or cutoff>=tip:
        raise ValueError('Require a pregame evidence cutoff')
    by_team={}
    for team in (row['away'],row['home']):
        by_team[team]={'quarterback':build_qb_scenario(event_id=row['eventId'],team=team,kickoff_at=tip,
                        cutoff_at=cutoff,lineup_receipts=lineup_receipts,qb_games=qb_games)}
    moves=market_report(market_snapshots,event_id=row['eventId'],kickoff=tip,home=row['home'],
                        away=row['away'],selection=row['home'],cutoff=cutoff)
    pressure_result=(pressure.for_game(row,cutoff) if pressure else
                     {'status':'unavailable','reason':'No verified in-season pressure charting attached.'})
    return {'eventId':row['eventId'],'cutoff':cutoff.isoformat(),'quarterbacks':by_team,
            'pressure':pressure_result,'market':moves,'usedInForecast':False,'publishPicks':False}
