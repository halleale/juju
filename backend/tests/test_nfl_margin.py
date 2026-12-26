from datetime import datetime, timedelta, timezone
import unittest

from backend.nfl_margin import MarginModel, outcomes
from backend.nfl_margin_shadow import exact_pairs, forecasts, summarize


class MarginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=MarginModel([
            {'anchor':3.,'margin':n%11-4+2*(n%2),'x':(float(n%2),0.)}
            for n in range(600)])

    def row(self):
        self.tip=datetime(2026,12,13,18,tzinfo=timezone.utc)
        self.capture=self.tip-timedelta(minutes=68)
        stat={'games':8,'passOff':.09,'passAllowed':.04,'sackTakenRate':.06,'sackMadeRate':.07}
        row=dict(home='Home',away='Away',eventId='fixture',decisionKey='test',kickoff=self.tip.isoformat(),
                 savedAt=self.capture.isoformat(),nflMatchupStats={
                     'source':'https://example.com/team', 'observedAt':(self.capture-timedelta(hours=8)).isoformat(),
                     'teams':{'Home':stat,'Away':{**stat,'passOff':.01}}})
        row['offers']=[dict(eventId='fixture',home='Home',away='Away',kickoff=row['kickoff'],
                            selection=side,bookKey=book,line=line,odds=-110,
                            providerUpdatedAt=row['savedAt'],capturedAt=row['savedAt'])
                       for book in ('draftkings','fanduel','betmgm')
                       for side,line in (('Home',-3.),('Away',3.))]
        return row

    def test_integer_margins_preserve_push_mass(self):
        pmf={2:.2,3:.3,4:.5}
        self.assertEqual(outcomes(pmf,-3),dict(cover=.5,push=.3,loss=.2))
        self.assertEqual(outcomes(pmf,-2.5),dict(cover=.8,push=0.,loss=.2))
        r=self.model.forecast(3,-3,(1.,0.))
        self.assertAlmostEqual(sum(r['model'].values()),1.)
        self.assertNotEqual(r['marginAdjustments']['opponent_adjusted_passing'],0.)
        self.assertEqual(r['modelVariants']['without_passing'],r['market'])
        self.assertEqual(r['modelVariants']['without_pressure'],r['model'])

    def test_frozen_live_timestamp_not_backdated_and_target_book_excluded(self):
        row=self.row()
        row['offers'][0]['line']=-4.
        row['offers'][1]['line']=4.
        x=forecasts(1,self.capture,[row],self.model,self.tip-timedelta(minutes=58))[0]
        self.assertFalse(x['inFreezeWindow'])
        self.assertEqual(x['marketMargin'],3.)
        self.assertEqual(x['quote']['line'],-4.)
        self.assertFalse(forecasts(1,self.capture,[row],self.model,self.tip))
        row['nflMatchupStats']['observedAt']=(self.capture+timedelta(seconds=1)).isoformat()
        self.assertFalse(forecasts(1,self.capture,[row],self.model,self.capture+timedelta(minutes=2)))

    def test_stale_future_and_swapped_quote_fail(self):
        row=self.row()
        for change in ({'providerUpdatedAt':(self.capture+timedelta(seconds=1)).isoformat()},
                       {'providerUpdatedAt':(self.capture-timedelta(minutes=16)).isoformat()},
                       {'eventId':'other'},{'home':'Away'}):
            changed=[{**row['offers'][0],**change},*row['offers'][1:]]
            self.assertNotIn('draftkings',exact_pairs({**row,'offers':changed},self.capture))

    def test_only_original_quote_is_graded_and_push_scores(self):
        row=self.row()
        frozen=forecasts(1,self.capture,[row],self.model,self.capture)
        q=frozen[0]['quote']
        grade=dict(eventId='fixture',decisionKey='test',quotes=[{**q,'homeScore':20,'awayScore':17,'settlement':'push'}])
        result=summarize(frozen,[grade])
        self.assertEqual(result['sameCutoff']['model']['games'],1)
        self.assertIsNone(result['latePregame']['model'])
        grade['quotes'][0]['odds']=-115
        self.assertIsNone(summarize(frozen,[grade])['sameCutoff']['model'])
