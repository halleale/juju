import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from backend.evidence import ingest
from backend.providers import timestamp
from backend.research_cut import read_cut
from backend.store import Store


class CollegeContextTest(unittest.TestCase):
    def test_partial_update_preserves_other_team_and_historical_cutoff(self):
        now = timestamp('2027-01-09T18:00:00Z')
        step = timedelta(minutes=1)
        kickoff = (now + 3*step).isoformat()
        away, home = 'NC State Wolfpack', 'North Carolina Tar Heels'
        q = dict(eventId='fixture', away=away, home=home, kickoff=kickoff, bookKey='test',
                 selection=home, line=-3.5, odds=-110, market='Spread', timestampScope='market',
                 providerUpdatedAt=(now-step/4).isoformat())
        url='https://theacc.com/sports/2025/12/29/availability-reporting-mbb.aspx'
        def row(team, player, status, when):
            return dict(kind='availability', team=team, player=player, status=status,
                        url=url, observedAt=when.isoformat(), validThrough=kickoff)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'test.sqlite'
            db=Store(path)
            db.save('odds','ncaab:spreads',{'quotes':[q]},now)
            ingest(db,'ncaab','fixture',[
                row(away,'Player Example A','Game Time Decision',now),
                row(home,'Player Example B','Out',now),
            ],now)
            ingest(db,'ncaab','fixture',[row(away,'Player Example A','Available',now+step)],now+step)
            ingest(db,'ncaab','fixture',[row(away,'Player Example A','Questionable',now)],now+2*step)
            def statuses(at):
                cut=read_cut(path,'fixture',at,'ncaab')
                self.assertFalse(cut['publishPicks'])
                return {r['team']:(r['status'],r['recordedAt']) for r in cut['context']}
            self.assertEqual(statuses(now)[away],('Game Time Decision',now.isoformat()))
            self.assertEqual(statuses(now+2*step),{
                away:('Available',(now+step).isoformat()),
                home:('Out',now.isoformat()),
            })
