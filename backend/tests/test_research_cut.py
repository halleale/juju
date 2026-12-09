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

    def test_college_total_replay_is_isolated_by_league_and_market(self):
        from backend.evidence import source
        self.save(self.quotes())
        q = [{**r, 'market':'Total', 'selection':'Over' if r['selection']=='H' else 'Under',
              'line':147.5} for r in self.quotes()]
        self.db.save('odds','ncaab:totals',{'quotes':q},self.at)
        for league in ('nfl','ncaab'):
            self.db.save('verified-context',f'{league}:x',
                         {'teams':['A','H'], 'kickoff':self.kickoff,
                          'entries':[{'kind':'availability','detail':league,
                                      'observedAt':self.at.isoformat(), 'validThrough':self.kickoff}]},self.at)
        result = read_cut(self.path,'x',self.at,'ncaab','totals')
        self.assertEqual(result['scope'],'ncaab:totals')
        self.assertEqual(result['status'],'usable')
        self.assertEqual({x['selection'] for x in result['quotes']},{'Over','Under'})
        self.assertEqual([x['detail'] for x in result['context']], ['ncaab'])
        self.assertEqual(read_cut(self.path,'x',self.at,'nba','totals')['status'],'no_saved_scan')
        self.assertEqual(source('https://www.secsports.com/reports'),'https://www.secsports.com/reports')
        with self.assertRaises(ValueError):
            source('https://secsports.com.fake.example/reports')

    def test_nba_availability_only_after_ingestion_and_scope_is_explicit(self):
        self.at = datetime(2026,12,9,1,15,tzinfo=timezone.utc)
        self.kickoff = '2026-12-09T02:30:00+00:00'
        away, home = 'San Antonio Spurs', 'Memphis Grizzlies'
        q = [{**r,'away':away,'home':home,'selection':home if r['selection']=='H' else away} for r in self.quotes()]
        self.db.save('odds','nba:spreads', {'quotes':q},self.at)
        data = {'publishedAt':'2026-12-09T01:00:00Z','url':'https://www.nba.com/players/injury-report',
                'rows':[{'gameDate':'2026-12-08','wallTime':'09:30','matchup':'SAS@MEM',
                         'team':away,'player':'Player, Example','status':'Questionable','reason':''}]}
        self.db.save('nba-official','injuries',data,self.at+timedelta(seconds=1))
        before = read_cut(self.path,'x',self.at,'nba')
        self.assertEqual(before['nbaReportCoverage']['scope'],'unverified')
        self.assertEqual(before['context'],[])
        after = read_cut(self.path,'x',self.at+timedelta(seconds=2),'nba')
        self.assertEqual(after['nbaReportCoverage']['teamsWithListedStatus'],[away])
        self.assertEqual(after['nbaReportCoverage']['scope'],'listed_players_only')
        self.assertIn('Questionable',after['context'][0]['detail'])
        self.assertFalse(after['publishPicks'])
        self.assertEqual(read_cut(self.path,'x',self.at+timedelta(minutes=50),'nba')['nbaReportCoverage']['scope'],'unverified')
