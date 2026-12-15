import unittest

from backend.agent_slate import render


class SlateTests(unittest.TestCase):
    def test_real_replay_and_demo_are_explicit_and_empty_is_not_a_pick(self):
        blank={'decisions':[],'settlements':[],'stillPending':0}
        r=dict(mode='saved_replay',startedAt='2026-12-11T00:29:00Z',recommendationsEnabled=False,
               leagues=dict.fromkeys(('nfl','nba','ncaab'),blank))
        page=render(r)
        self.assertIn('Replay of real saved data',page)
        self.assertIn('href="/demo.html"',page)
        self.assertIn('No finals graded in this report',page)
        self.assertEqual(page.count('No eligible pregame matchups'),3)
        with self.assertRaises(ValueError):
            render(dict(r,recommendationsEnabled=True))

    def test_verified_final_can_show_a_push_without_a_recommendation(self):
        blank={'decisions':[],'settlements':[],'stillPending':0}
        offer=dict(home='Home',away='Away',homeScore=24,awayScore=20,selection='Home',line=-4,
                   capturedAt='2026-12-11T00:14:00Z',bookKey='draftkings',
                   settlement='push',resultSourceUrl='https://the-odds-api.com/liveapi/guides/v4/')
        r=dict(mode='live',startedAt='2026-12-12T00:29:00Z',recommendationsEnabled=False,
               leagues={**dict.fromkeys(('nba','ncaab'),blank),'nfl':{**blank,'settlements':[{'offers':[offer]}]}})
        page=render(r)
        self.assertIn('Away 20, Home 24',page)
        self.assertIn('Home -4 · DraftKings · <strong>push</strong>',page)
        self.assertIn('1 graded saved research record',page)

    def test_college_card_separates_sourced_no_pick_and_missing_data(self):
        from backend.agent_slate import matchup
        stamp='2026-12-12T00:00:00Z'
        row=dict(home='Home',away='Away',league='ncaab',kickoff='2026-12-12T21:00:00Z',
                 savedAt=stamp,offers=[dict(bookKey='fanduel',selection=team,line=line,odds=-110,providerUpdatedAt=stamp)
                                      for team,line in [('Away',4),('Home',-4)]],moves=[],evidence=[])
        self.assertIn('No read · matchup evidence missing',matchup(row,True))
        self.assertIn('No read · incomplete market',matchup({**row,'offers':row['offers'][:1]},True))
        row['collegeNote']=[dict(title='A sourced angle',text='Details here',sources=['https://example.com/game'])]
        view=matchup(row,True)
        self.assertLess(view.index('No pick · matchup reviewed'),view.index('A sourced angle'))
        self.assertIn('A Home win by 5 or more covers. A 4-point win pushes.',view)
        self.assertIn('Not a live offer.',view)
        self.assertIn('No price trigger or cover probability is validated',view)
        self.assertIn('What would change it',view)
        self.assertNotIn('Why Juju passed',view)

    def test_college_chart_matches_reference_and_labels_conflicting_move(self):
        from backend.agent_slate import saved_movement
        prior='2026-12-12T00:00:00Z'
        current='2026-12-12T01:00:00Z'
        offer={'line':-4.5,'odds':-110,'providerUpdatedAt':current}
        move=dict(kind='spread',selection='Home',bookKey='fanduel',fromLine=-3.5,toLine=-4.5,
                  fromOdds=-110,toOdds=-110,fromUpdatedAt=prior,toUpdatedAt=current)
        discord={**move,'bookKey':'draftkings','fromLine':-5}
        view=saved_movement(dict(home='Home',moves=[move,discord]),'fanduel',{'Home':offer})
        for expected in ('<svg','-3.5 (-110)','-4.5 (-110)','not the opener','No verified explanation','other way'):
            self.assertIn(expected,view)
        self.assertNotIn('<svg',saved_movement(dict(home='Home',moves=[discord]),'fanduel',{'Home':offer}))
        self.assertNotIn('<svg',saved_movement(dict(home='Home',moves=[{**move,'toUpdatedAt':prior}]),'fanduel',{'Home':offer}))

    def test_college_chart_does_not_present_price_only_as_spread_movement(self):
        from backend.agent_slate import saved_movement
        prior='2026-12-12T00:00:00Z'
        current='2026-12-12T01:00:00Z'
        offer={'line':-4.5,'odds':-101,'providerUpdatedAt':current}
        move=dict(kind='price',selection='Home',bookKey='fanduel',fromLine=-4.5,toLine=-4.5,
                  fromOdds=-115,toOdds=-101,fromUpdatedAt=prior,toUpdatedAt=current)
        view=saved_movement(dict(home='Home',moves=[move]),'fanduel',{'Home':offer})
        self.assertIn('payout changed; spread held',view)
        self.assertNotIn('<svg',view)

    def test_nfl_card_distinguishes_qb_watch_and_missing_evidence(self):
        from backend.agent_slate import matchup
        stamp='2026-12-13T14:00:00Z'
        row=dict(home='Home',away='Away',league='nfl',kickoff='2026-12-13T18:00:00Z',savedAt=stamp,
                 offers=[dict(bookKey='fanduel',selection=t,line=n,odds=-110,providerUpdatedAt=stamp)
                         for t,n in [('Away',3),('Home',-3)]],moves=[],evidence=[],sourceUrl='https://example.com/odds')
        self.assertIn('No read · lineup evidence missing',matchup(row))
        row['evidence']=[dict(kind='availability',team='Away',player='Test QB',position='QB',status='Questionable',
                              sourceUrl='https://www.nfl.com/injuries/',detail='Test QB listed questionable')]
        card=matchup(row)
        self.assertIn('Watch · quarterback status',card)
        self.assertIn('does not establish the starter',card)
        self.assertIn('A 3-point win pushes',card)
        self.assertIn('What would change it',card)
        self.assertNotIn('cover chance:',card.lower())

    def test_watch_queue_only_lists_upcoming_named_qb_checks(self):
        from datetime import datetime, timezone
        from backend.agent_slate import nfl_watch_list
        row={'home':'Home','away':'Away','kickoff':'2026-12-13T18:00:00Z','eventId':'test',
             'nflNextCheck':{'kind':'confirm_quarterback','player':'QB Example'}}
        at=datetime(2026,12,13,14,tzinfo=timezone.utc)
        html=nfl_watch_list([row,{**row,'eventId':'old','kickoff':'2026-12-13T12:00:00Z'},
                             {**row,'eventId':'other','nflNextCheck':{'kind':'verify_lineup'}}],at)
        self.assertIn('Research priorities, not picks',html)
        self.assertIn('href="#game-test"',html)
        self.assertNotIn('game-old',html)
        self.assertNotIn('game-other',html)

    def test_coverage_score_never_uses_odds_payout_as_confidence(self):
        from backend.agent_slate import research_checks,research_score
        at='2026-12-13T15:00:00Z'
        row=dict(home='Home',away='Away',league='nfl',
                 offers=[dict(bookKey='fanduel',selection=t,line=n,odds=-110,providerUpdatedAt=at) for t,n in [('Away',3),('Home',-3)]],
                 evidence=[dict(kind='availability',team=t,checkedAt=at,sourceUrl='https://www.nfl.com/injuries/') for t in ('Home','Away')],
                 nflMatchupStats={'source':'https://example.com/stats','observedAt':at,'teams':{'Home':{},'Away':{}}})
        self.assertIn('Research coverage: 3/4 checks',research_score(row))
        self.assertIn('Cover prediction: not validated',research_score(row))
        self.assertIn('Game-day lineups confirmed: Not verified',research_score(row))
        updated={**row,'offers':[{**q,'odds':-360} for q in row['offers']]}
        self.assertEqual(research_checks(updated),research_checks(row))
        no_time={**row,'offers':[{**q,'providerUpdatedAt':None} for q in row['offers']]}
        self.assertIn('Research coverage: 2/4 checks',research_score(no_time))
        no_data={**row,'evidence':[],'nflMatchupStats':None}
        self.assertIn('Research coverage: 1/4 checks',research_score(no_data))

    def test_nfl_matchup_leads_with_verified_why_and_keeps_score_secondary(self):
        from backend.agent_slate import matchup, matchup_stat_take
        at='2026-12-13T15:00:00Z'
        url='https://www.nfl.com/injuries/'
        metrics=dict(passOff=.08,passAllowed=.09,sackTakenRate=.101,sackMadeRate=.085,games=12)
        row=dict(home='Home',away='Away',league='nfl',kickoff='2026-12-13T18:00:00Z',savedAt=at,
                 sourceUrl='https://example.com/odds', moves=[],offers=[
                     dict(bookKey='fanduel',selection=t,line=n,odds=-110,providerUpdatedAt=at)
                     for t,n in [('Away',3),('Home',-3)]],
                 evidence=[dict(kind='availability',team='Home',player='Test QB',position='QB',status='Questionable',
                                sourceUrl=url,detail='Test QB listed questionable')],
                 nflLineupUpdates=[dict(team='Home',player='Test QB',status='Out',sourceUrl=url,checkedAt=at)],
                 nflMatchupStats=dict(usedInForecast=False,observedAt=at,week=13,source='https://github.com/nflverse',
                                      teams={'Home':metrics,'Away':metrics}))
        html=matchup(row)
        summary=html.split('</summary>',1)[0]
        self.assertIn('Why:</strong> Test QB is out.',summary)
        self.assertNotIn('Questionable',html)
        self.assertLess(html.index('The matchup case'),html.index('What would change it'))
        self.assertLess(html.index('What would change it'),html.index('Research coverage:'))
        self.assertIn('10.1% of dropbacks',html)
        self.assertIn('not a projection for the replacement quarterback',html)
        self.assertIn('Both offenses have a historical passing angle',matchup_stat_take(row))
        self.assertIn('Cover prediction: not validated',html)

    def test_private_mvp_separates_started_games_and_never_prints_forecast_percent(self):
        from datetime import datetime,timezone
        stamp='2026-12-13T16:40:00Z'
        base=dict(league='nba',away='Away',home='Home',offers=[],moves=[],evidence=[],savedAt=stamp,sourceUrl='https://example.com/odds')
        nba={'decisions':[{**base,'kickoff':'2026-12-12T18:00:00Z'},{**base,'kickoff':'2026-12-13T22:00:00Z'}],
             'settlements':[],'stillPending':0,'savedResearchAt':stamp}
        blank={'decisions':[],'settlements':[],'stillPending':0}
        report=dict(startedAt=stamp,recommendationsEnabled=False,defaultLeague='nfl',
                    leagues={'nba':nba,'ncaab':blank,'nfl':{**blank,'shadowSummary':{'frozen':9,'sameCutoff':0}}})
        page=render(report,now=datetime(2026,12,13,18,tzinfo=timezone.utc))
        self.assertIn('data-default-league="nfl"',page)
        self.assertIn('9 test forecasts were saved before kickoff. 0 met the evaluation cutoff.',page)
        self.assertIn('Research snapshot:',page)
        upcoming=page.split('id="current-nba">',1)[1].split('id="past-nba">',1)[0]
        past=page.split('id="past-nba">',1)[1].split('</section>',1)[0]
        self.assertIn('2026-12-13T22:00:00Z',upcoming)
        self.assertNotIn('2026-12-12T18:00:00Z',upcoming)
        self.assertIn('2026-12-12T18:00:00Z',past)

    def test_owner_test_leans_show_correct_away_probability_and_warning(self):
        from backend.agent_slate import private_test_leans
        q={'selection':'Home','line':-3.,'odds':-110,'bookKey':'fanduel','capturedAt':'2026-12-13T16:54:00Z'}
        f={'quote':q,'oppositeQuote':{**q,'selection':'Away','line':3.},'frozenAt':'2026-12-13T17:08:00Z',
           'model':{'cover':.38,'loss':.54,'push':.08},'market':{'cover':.39,'loss':.53,'push':.08}}
        html=private_test_leans([f])
        self.assertIn('Test leans · not picks',html)
        self.assertIn('Away +3 (-110)',html)
        self.assertIn('Model 54.0% cover · market-only 53.0% · 8% push',html)
        self.assertIn('after the evaluation cutoff',html)
        self.assertEqual(private_test_leans([]),'')
