from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock
from backend.nba_injuries import current_evidence
from backend.providers import timestamp
from backend.web_research import filtered_report, _evidence_prompt


class ResearchQualityTest(TestCase):
    def setUp(self):
        self.now = timestamp('2026-12-09T01:12:00Z')
        self.game = dict(league='nba',home='Memphis Grizzlies',away='San Antonio Spurs',kickoff='2026-12-09T02:40:00Z')
        self.schedule = dict(home='MEM',away='SAS',tip='2026-12-09T02:30:00Z',status=1)
        self.player = dict(team='San Antonio Spurs',matchup='SAS@MEM',player='Example, Player',
                           status='Out',gameDate='2026-12-08',wallTime='09:30')
        self.report = dict(publishedAt='2026-12-08T20:00:00-05:00',rows=[self.player],
                           url='https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-08_08_00PM.pdf')

    def view(self,report=None,game=None,delay=0):
        db = Mock()
        db.latest.side_effect = [dict(data=dict(games=[self.schedule]),ingestedAt=self.now.isoformat()),
                                 dict(data=report or self.report,ingestedAt=self.now.isoformat())]
        return current_evidence(db,game or self.game,self.now+timedelta(minutes=delay))

    def test_fresh_status_at_official_start_only(self):
        self.assertEqual(self.view()[0]['status'],'Out')
        self.assertFalse(self.view(delay=48))
        self.assertFalse(self.view(delay=-1))
        self.assertFalse(self.view(game=dict(self.game,kickoff='2026-12-09T02:50:00Z')))
        self.assertFalse(self.view(report=dict(self.report,url='https://example.org/injury.pdf')))
        self.assertFalse(self.view(report=dict(self.report,rows=[dict(self.player,matchup='MEM@SAS')])))
        self.assertFalse(self.view(report=dict(self.report,rows=[self.player,dict(self.player,status='Available')])))

    def test_college_compound_status_and_nfl_weather(self):
        from backend.web_research import usable_claim
        item = dict(detail='Player A is questionable; Player B is out.',sourceUrl='https://example.org/team')
        self.assertFalse(usable_claim('ncaab','injuries',item))
        self.assertTrue(usable_claim('nfl','situational',dict(item,detail='Snow expected Sunday.')))

    def test_suppress_status_and_fixture_filler_without_rewriting_history(self):
        injury = dict(detail='A player is questionable for tonight.',sourceUrl='https://example.org/1')
        listing = dict(detail='The hosts play Wednesday, Dec. 30.',sourceUrl='https://example.org/2')
        context = dict(detail='They return Wednesday after an 11-day break.',sourceUrl='https://example.org/3')
        report = dict(league='nba',researchConfidence='source_linked_ai_report_not_model_forecast',
                      state='live',injuries=[injury],situational=[listing,context],matchup=[injury],
                      sources=[x['sourceUrl'] for x in (injury,listing,context)])
        clean = filtered_report(report)
        self.assertEqual(clean['sources'],[context['sourceUrl']])
        self.assertEqual(clean['summary'],context['detail'])
        self.assertEqual(report['injuries'],[injury])
        self.assertEqual(filtered_report(dict(report,situational=[listing]))['state'],'unavailable')
        self.assertEqual(filtered_report(dict(report,league='nfl'))['injuries'],[injury])
        self.assertIn('Omit injuries',_evidence_prompt(self.game))
