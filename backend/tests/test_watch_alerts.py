from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from backend import personalization as p
from backend.store import Store
from backend.watch_alerts import card_alerts

NOW = datetime(2026, 12, 26, 14, tzinfo=timezone.utc)
AT = NOW.isoformat()
WATCH = {'nba:x'}


def card():
    offer = dict(selection='Home', bookKey='testbook', line=-2.5, odds=-110, capturedAt=AT)
    return dict(league='nba', eventId='x', home='Home', away='Away',
                kickoff=(NOW+timedelta(hours=1)).isoformat(),
                brief={'web': dict(kind='web', observedAt=AT, detail='Rest update', sourceUrl='https://example.org/news')},
                recommendationsEnabled=True, publishPicks=True, offers=[offer],
                pick=dict(offer, tier='PLAY', market='Spread', recommendationsEnabled=True,
                          modelValidated=True, why='Reason', countercase='Risk', coverProbability=.54))


def slate(*games):
    group = dict(games=games, marketSnapshotStatus='saved', coverage={'marketSnapshotStatus':'saved'})
    return dict(leagues={'nba':group}, recommendationsEnabled=True, marketUpdates='scheduled')


class WatchAlertTests(TestCase):
    def test_saved_cards_only(self):
        game = card()
        self.assertEqual([v['kind'] for v in card_alerts(slate(game), WATCH, NOW)], ['research','pick'])
        for change in (dict(sample=True), dict(scheduleOnly=True), dict(scheduleChanged=True),
                       dict(kickoff=AT), dict(league='nfl')):
            self.assertEqual(card_alerts(slate(dict(game, **change)), WATCH, NOW), [])
        self.assertEqual(card_alerts(slate(game,game), WATCH, NOW), [])
        self.assertEqual(card_alerts(slate(game), {'nfl:x'}, NOW), [])
        self.assertEqual(card_alerts(slate(game), WATCH, NOW+timedelta(minutes=31)), [])

    def test_publication_and_source_gates(self):
        game = card()
        for data in (dict(slate(game), recommendationsEnabled=False), dict(slate(game), marketUpdates='paused'),
                     slate(dict(game, publishPicks=False)), slate(dict(game, offers=[])),
                     slate(dict(game, pick=dict(game['pick'], odds=-115))),
                     slate(dict(game, pick=dict(game['pick'], modelValidated=False)))):
            self.assertEqual([e['kind'] for e in card_alerts(data, WATCH, NOW)], ['research'])
        for change in (dict(researchGap='line_changed'),dict(webResearch={'state':'stale'}),dict(brief=None)):
            self.assertEqual([e['kind'] for e in card_alerts(slate(dict(game, **change)), WATCH, NOW)], ['pick'])
        self.assertEqual([e['kind'] for e in card_alerts(slate(game), WATCH, NOW+timedelta(minutes=6))], ['research'])

    def test_topics_are_scoped_and_repeated_observations_do_not_notify_again(self):
        with TemporaryDirectory() as tmp, mock.patch.object(p,'push_config',return_value={'enabled':True}), \
                mock.patch('backend.watch_alerts.saved_alerts') as read:
            db=Store(Path(tmp)/'test.sqlite')
            sender=mock.Mock(return_value=201)
            first='https://web.push.apple.com/first'
            other='https://web.push.apple.com/second'
            with mock.patch.object(p,'validate_subscription',side_effect=lambda sub:sub):
                p.save_subscription(db,'one',{'endpoint':first},['nba:x'],['research'])
                p.save_subscription(db,'two',{'endpoint':other},['nba:x'])
            line=dict(league='nba',eventId='x',trigger='line_move',generatedAt=AT)
            injury=dict(line,trigger='injury_flip')
            read.return_value=card_alerts(slate(card()),WATCH,NOW)
            result=p.notify_matches(db,[line,injury],NOW,sender,include_slate=True)
            self.assertEqual(result,{'sent':3,'failed':0})
            self.assertEqual([c.args[0]['endpoint'] for c in sender.call_args_list],[other,other,first])
            self.assertIn('research',sender.call_args.args[1]['body'])
            self.assertFalse(p.update_watches(db,'two',first,['nba:x'],['pick']))
            for event in read.return_value:
                event['generatedAt']=(NOW+timedelta(seconds=15)).isoformat()
            self.assertEqual(p.notify_matches(db,[line,injury],NOW,sender,include_slate=True)['sent'],0)
            p.update_watches(db,'one',first,['nba:x'],['pick'])
            self.assertEqual(p.notify_matches(db,[],NOW,sender,include_slate=True)['sent'],1)
            p.update_watches(db,'one',first,['nba:x'],[])
            p.update_watches(db,'one',first,['nba:x'])
            read.reset_mock()
            self.assertEqual(p.notify_matches(db,[],NOW,sender,include_slate=True)['sent'],0)
            read.assert_not_called()
            p.update_watches(db,'one',first,['nba:x'],['research','injury_flip'])
            read.side_effect=RuntimeError('offline')
            result=p.notify_matches(db,[injury],NOW,sender,include_slate=True)
            self.assertTrue(result['slateUnavailable'])
            self.assertEqual(result['sent'],1)
