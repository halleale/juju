from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.alternate_scores import college_finals, collect_college, url
from backend.nba_schedule import collect_schedule
from backend.providers import Providers, ProviderError, timestamp
from backend.schedule_feed import collect_sites, source_url
from backend.settlement_evidence import Scoreboards
from backend.store import Store
from backend.training_results import collect


class AlternateTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name)/'test.sqlite')
        self.day = '2026-12-30'
        self.tip = timestamp(self.day+'T17:00:00Z')
        self.now = self.tip + timedelta(hours=3)
        self.calls = []
        self.game = dict(gameID='235',gameState='final',finalMessage='FINAL',startDate='12/30/2026',
                         startTimeEpoch=str(int(self.tip.timestamp())),
                         home=dict(score='80',winner=True,names=dict(seo='michigan')),
                         away=dict(score='70',winner=False,names=dict(seo='toledo')))
        self.client = Providers(self.db,self.fetch,lambda:self.now)

    def fetch(self, link):
        self.calls.append(link)
        if link != url('ncaab',self.day):
            raise ProviderError('Provider returned HTTP 403')
        return json.dumps(dict(games=[dict(game=self.game)])), {}

    def test_denied_feed_is_held_across_leagues_and_retried(self):
        with self.assertRaises(ProviderError):
            collect_sites(self.client,'nba')
        with self.assertRaisesRegex(ProviderError,'access_cooldown'):
            collect_sites(self.client,'ncaab')
        self.assertEqual(collect(self.client,'nba')['dates'],0)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(collect_college(self.client)['finals'],1)
        self.assertEqual(collect_college(self.client)['status'],'cooldown')
        self.now += timedelta(hours=2)
        with self.assertRaisesRegex(ProviderError,'403'):
            collect_sites(self.client,'nba')
        self.assertEqual(len(self.calls),3)

    def test_only_complete_known_contests(self):
        for edit in [dict(gameState='live'),dict(home=dict(self.game['home'],winner=False)),
                     dict(away=dict(self.game['away'],names=dict(seo='unknown')))]:
            body = json.dumps(dict(games=[dict(game=dict(self.game,**edit))]))
            self.assertEqual(college_finals(body,self.day),[])
        with self.assertRaises(ValueError):
            college_finals(json.dumps(dict(games=[dict(game=self.game)]*2)),self.day)

    def test_two_sources_required_and_later_disagreement_blocks(self):
        row = dict(eventId='123',home='Michigan Wolverines',away='Toledo Rockets',
                   league='ncaab',kickoff=self.tip.isoformat())
        final = dict(row,kickoff=(self.tip+timedelta(minutes=3)).isoformat(),
                     homeScore=80,awayScore=70,providerUpdatedAt=self.now.isoformat())
        def proof():
            return Scoreboards(self.db,'ncaab',self.now).confirm(row,self.tip-timedelta(hours=1),final)
        collect_college(self.client)
        self.assertIsNone(proof())
        self.db.save('odds-finals','ncaab',dict(results=[final]),self.now)
        self.assertEqual(proof()['scoreboardEventId'],'ncaa:ncaab:235')
        game = dict(row,eventId='espn:ncaab:1',sourceEventId='1',homeScore=80,awayScore=70)
        data = dict(day=self.day,ok=True,sourceUrl=source_url('ncaab',self.day),games=[game])
        self.db.save('training-finals-ncaab',self.day,data,self.now)
        self.assertEqual(proof()['scoreboardEventId'],'ncaa:ncaab:235')
        game['awayScore']=71
        self.db.save('training-finals-ncaab',self.day,data,self.now)
        self.assertIsNone(proof())

    def test_nba_scores_are_separate_from_schedule(self):
        card = dict(gameId='0022600101',leagueId='00',gameTimeUtc=self.tip.isoformat(),
                    gameStatus=3,gameStatusText='Final',homeTeam=dict(teamTricode='ATL',score=98),
                    awayTeam=dict(teamTricode='NYK',score=96))
        def fetch(link):
            props = dict(selectedDate=self.day,hasError=False,
                         gameCardFeed=dict(modules=[dict(cards=[dict(cardData=card)])]))
            payload = json.dumps(dict(props=dict(pageProps=props)))
            return ('<script id="__NEXT_DATA__">'+payload+'</script>').encode(), {}
        games = collect_schedule(self.db,self.day,self.now,fetch)
        self.assertNotIn('homeScore',games[0])
        final = self.db.latest('alternate-finals-nba',self.day)['data']['games'][0]
        self.assertEqual((final['home'],final['awayScore']),('Atlanta Hawks',96))
