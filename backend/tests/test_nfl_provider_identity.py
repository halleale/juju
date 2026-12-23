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


class SnapshotHistoryTests(TestCase):
    fixture = ProviderIdentityTests.fixture
    quote = ProviderIdentityTests.quote
    time = ProviderIdentityTests.time
    def history(self, snapshots, fixtures=None):
        from backend.nfl_provider_identity import audit_snapshot_history
        return audit_snapshot_history(fixtures or [self.fixture],[
            dict(observedAt=f'2026-12-13T20:{i+10:02d}:00Z',quotes=rows)
            for i,rows in enumerate(snapshots)])

    def test_rekey_is_quarantined_without_mutating_old_receipt(self):
        rows = self.history([[self.quote], [], [dict(self.quote,eventId='provider-2')],
                             [self.quote]])
        self.assertEqual([r['games'][0]['state'] for r in rows],
                         ['exact_identity','provider_event_missing',
                          'cross_snapshot_provider_rekey','cross_snapshot_provider_rekey'])
        self.assertEqual(rows[0]['games'][0]['providerEventId'],'provider-1')
        self.assertNotIn('providerEventId',rows[2]['games'][0])
        self.assertNotIn('providerEventId',rows[3]['games'][0])

    def test_provider_reused_for_different_game(self):
        second = dict(self.fixture,eventId='other',home='A',away='B')
        later = dict(self.quote,home='A',away='B')
        reports = self.history([[self.quote],[later],[self.quote]], [self.fixture,second])
        matches = [{x['eventId']:x['state'] for x in r['games']} for r in reports]
        self.assertEqual(matches[1]['other'],'cross_snapshot_provider_reused')
        self.assertEqual(matches[2][self.fixture['eventId']], 'cross_snapshot_provider_reused')

    def test_timestamp_drift_does_not_establish_alias(self):
        rows = self.history([[dict(self.quote,eventId='other',kickoff='2026-12-13T21:25:01Z')],
                             [self.quote],[self.quote]])
        self.assertEqual([r['games'][0]['state'] for r in rows],
                         ['kickoff_mismatch','exact_identity','exact_identity'])

    def test_duplicate_or_out_of_order_timestamps_rejected(self):
        from backend.nfl_provider_identity import audit_snapshot_history
        s = dict(observedAt=self.time,quotes=[self.quote])
        for rows in ([s,s],[s,dict(s,observedAt='2026-12-13T20:12:00Z')]):
            with self.assertRaises(ValueError):
                audit_snapshot_history([self.fixture],rows)
