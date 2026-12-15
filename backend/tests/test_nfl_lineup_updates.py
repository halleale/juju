from datetime import datetime, timezone
from unittest import TestCase
from backend.nfl_lineup_updates import REVIEWED, confirm_qb_out, current_evidence
from backend.providers import timestamp

GAME,SPEC=next(iter(REVIEWED.items()))
TIP=timestamp(GAME[-1])
NOW=datetime(2026,12,13,15,tzinfo=timezone.utc)
ARTICLE="""<script type="application/ld+json">{"@type":"NewsArticle","headline":"NFL Week 14 injury report","dateModified":"2026-12-12T21:42:49Z"}</script>
<strong>WHEN:</strong> <a href="https://www.nfl.com/games/bears-at-dolphins-2026-reg-14">1:00 p.m. ET</a>
<h3>BEARS</h3><ul><li><strong>OUT:</strong> TE Player (arm)</li></ul>
<h3>DOLPHINS</h3><ul><li><strong>OUT:</strong> QB <a>Malik Willis</a> (groin)</li></ul>"""


class LineupUpdateTests(TestCase):
    def test_newer_official_out_is_not_starter_confirmation(self):
        r=confirm_qb_out(ARTICLE,SPEC,TIP,NOW)
        self.assertEqual(r['status'],'Out')
        self.assertFalse(r['starterConfirmed'])
        row={'evidence':[{'team':'Miami Dolphins','player':'Malik Willis','status':'Questionable'}],
             'nflLineupUpdates':[{**r,'team':'Miami Dolphins'}]}
        self.assertEqual(current_evidence(row)[0]['status'],'Out')
        self.assertEqual(row['evidence'][0]['status'],'Questionable')

    def test_reject_wrong_fixture_future_update_conflict_and_post_tip(self):
        for bad in (ARTICLE.replace('1:00','4:00'),ARTICLE.replace('DOLPHINS','TITANS'),
                    ARTICLE.replace('2026-12-12T21','2026-12-13T17'),
                    ARTICLE.replace('QB <a>Malik Willis</a>','WR <a>Malik Willis</a>'),
                    ARTICLE.replace('QB <a>Malik Willis</a> (groin)</li>','QB Malik Willis (groin)</li><li>QUESTIONABLE: QB Malik Willis (groin)</li>')):
            self.assertIsNone(confirm_qb_out(bad,SPEC,TIP,NOW))
        self.assertIsNone(confirm_qb_out(ARTICLE,SPEC,TIP,TIP))
