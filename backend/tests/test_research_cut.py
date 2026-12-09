import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.research_cut import read_cut, SCOPE
from backend.store import Store


class ResearchCutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'r.sqlite'
        self.db = Store(self.path)
        self.at = datetime(2026, 12, 10, 23, tzinfo=timezone.utc)
        self.kickoff = (self.at+timedelta(hours=2)).isoformat()

    def quotes(self, updated=None):
        return [dict(eventId='x', away='A', home='H', kickoff=self.kickoff, bookKey=b, selection=s,
                     market='Spread', line=n, odds=-110, timestampScope='market',
                     providerUpdatedAt=(updated or self.at-timedelta(seconds=15)).isoformat())
                for b in ('a','b','c') for s,n in [('H',-3.5),('A',3.5)]]

    def save(self, quotes, recorded=None):
        self.db.save('odds', SCOPE, {'quotes':quotes}, recorded or self.at-timedelta(seconds=10))
        return self.db.latest('odds', SCOPE)['snapshotId']

    def cut(self):
        return read_cut(self.path, 'x', self.at)

    def test_excludes_future_snapshots_and_future_ingestion_of_backdated_news(self):
        first = self.save(self.quotes())
        evidence = {'teams':['A','H'], 'kickoff':self.kickoff, 'entries':[
            {'kind':'availability','detail':'Starter listed out',
             'observedAt':(self.at-timedelta(minutes=1)).isoformat(), 'validThrough':self.kickoff}]}
        self.db.save('verified-context', 'nfl:x', evidence, self.at+timedelta(seconds=1))
        self.save(self.quotes(), self.at+timedelta(microseconds=100))
        row = self.cut()
        self.assertEqual((row['status'],row['oddsSnapshotId'],row['context']), ('usable',first,[]))
        self.assertEqual(row['quotes'][0]['marketProbability'], .5)
        self.assertEqual({x['bookKey'] for x in row['quotes'][0]['benchmarkSources']}, {'b','c'})
        self.assertFalse(row['publishPicks'])
        self.db.save('verified-context', 'nfl:x', evidence, self.at-timedelta(seconds=1))
        self.assertEqual(self.cut()['context'][0]['detail'], 'Starter listed out')

    def test_later_empty_scan_does_not_resurrect_a_quote(self):
        self.save(self.quotes())
        self.save([], self.at)
        self.assertEqual(self.cut()['status'],'event_not_on_scan')

    def test_ambiguous_pairs_stale_quotes_and_whole_points_do_not_get_a_benchmark(self):
        q = self.quotes()
        self.save(q[:4] + [q[2]] + [{**r, 'line': 3 if r['selection']=='A' else -3} for r in q[4:]])
        row = self.cut()
        self.assertEqual(row['status'],'incomplete')
        self.assertTrue(all(x['marketProbability'] is None for x in row['quotes']))
        self.save(self.quotes(self.at-timedelta(minutes=10)), self.at)
        self.assertEqual(self.cut()['quotes'], [])

    def test_checks_official_publication_time_not_just_report_check(self):
        sid = self.save(self.quotes())
        body = [{'eventId':'x','kickoff':self.kickoff,
                 'injuries':{'checkedAt':(self.at-timedelta(seconds=15)).isoformat(),'entries':[]}}]
        with self.db.connect() as conn:
            conn.execute('INSERT INTO pregame_briefings VALUES(?,?,?,?,?,?)', (
                sid, None, self.at.isoformat(), (self.at+timedelta(seconds=15)).isoformat(), 'test',json.dumps(body)))
        self.assertEqual(self.cut()['context'], [])
