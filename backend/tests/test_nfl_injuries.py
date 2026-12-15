from datetime import datetime, timezone
from unittest import TestCase

from backend.injuries import parse_report


class NflReportTests(TestCase):
    def test_team_slug_with_digits_keeps_verified_identity(self):
        q={'away':'Los Angeles Rams','home':'San Francisco 49ers','kickoff':'2026-12-13T21:25:00Z'}
        html='''<h1>2026 NFL Injury Report</h1><h2 class="d3-o-section-title">Sunday, December 13th</h2>
<section class="nfl-o-injury-report__unit">
<a class="nfl-c-matchup-strip__team-fullname" href="/teams/los-angeles-rams/">Rams</a>
<a class="nfl-c-matchup-strip__team-fullname" href="/teams/san-francisco-49ers/">49ers</a>
<div class="d3-o-section-sub-title"><span>Rams</span></div><table><th>Game Status</th>
<tr><td>Player A</td><td>LB</td><td>Knee</td><td>DNP</td><td>Out</td></tr></table>
<div class="d3-o-section-sub-title"><span>49ers</span></div><table><th>Game Status</th>
<tr><td>Player B</td><td>WR</td><td>Shoulder</td><td>LP</td><td>Questionable</td></tr></table>
</section>'''
        at=datetime(2026,12,13,14,tzinfo=timezone.utc)
        match=parse_report(html,q,at)
        self.assertEqual([x['teamName'] for x in match['entries']],[q['away'],q['home']])
        self.assertIsNone(parse_report(html,{**q,'home':'San Francisco 48ers'},at))
