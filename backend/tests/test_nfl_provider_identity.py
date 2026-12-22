from unittest import TestCase
from backend.nfl_provider_identity import audit_identity


class ProviderIdentityTests(TestCase):
    fixture = dict(league='nfl',eventId='2026_14_GB_CHI',home='Chicago Bears',
                   away='Green Bay Packers',kickoff='2026-12-13T21:25:00Z',
                   scheduleSource='saved schedule')
    quote = dict(league='nfl',eventId='provider-1',home='Chicago Bears',
                 away='Green Bay Packers',kickoff='2026-12-13T21:25:00Z')
    time = '2026-12-13T20:13:00Z'

    def audit(self,rows,fixtures=None,at=None):
        return audit_identity(fixtures or [self.fixture],rows,at or self.time)

    def test_multiple_book_rows_do_not_create_multiple_events(self):
        rows = [dict(self.quote,bookKey=k) for k in ('a','b')]
        out = self.audit(rows)
        self.assertEqual(out['expectedGames'],1)
        self.assertEqual(out['games'][0]['state'],'exact_identity')
        self.assertEqual(out['games'][0]['providerEventId'],'provider-1')

    def test_drift_rekey_orientation_and_after_kickoff_abstain(self):
        cases = [
            ([dict(self.quote,kickoff='2026-12-13T21:25:01Z')],self.time,'kickoff_mismatch'),
            ([self.quote,dict(self.quote,eventId='provider-2')],self.time,'ambiguous_provider_identity'),
            ([self.quote,dict(self.quote,kickoff='2026-12-13T21:26:00Z')],self.time,'conflicting_provider_identity'),
            ([self.quote,dict(self.quote,eventId='provider-2',kickoff='2026-12-13T21:26:00Z')],self.time,'ambiguous_provider_identity'),
            ([dict(self.quote,home=self.quote['away'],away=self.quote['home'])],self.time,'orientation_mismatch'),
            ([self.quote],'2026-12-13T21:25:00Z','not_pregame'),
            ([self.quote,dict(self.quote,kickoff='')],self.time,'conflicting_provider_identity'),
        ]
        for quotes,at,state in cases:
            with self.subTest(state=state):
                item=self.audit(quotes,at=at)['games'][0]
                self.assertEqual(item['state'],state)
                self.assertNotIn('providerEventId',item)

    def test_missing_quote_is_visible_and_unrelated_provider_cannot_add_fixture(self):
        out=self.audit([dict(self.quote,home='A',away='B')])
        self.assertEqual(out['expectedGames'],1)
        self.assertEqual(out['games'][0]['state'],'provider_event_missing')

    def test_shared_provider_id_across_duplicate_schedule_fixture_abstains(self):
        out=self.audit([self.quote],fixtures=[self.fixture,dict(self.fixture,eventId='another-fixture')])
        self.assertEqual([x['state'] for x in out['games']],['ambiguous_schedule_identity']*2)
