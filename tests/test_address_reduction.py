import unittest

from gainbench.reduction.service import inspect
from sample import decode, fragment, layout, samples


def canon_records():
    """The four physical live readings from fixtures/sweep-*.jsonl."""
    return [
        fragment(head='east', part=0, shipment='east-0', value=9, weight=1),
        fragment(head='east', part=1, shipment='east-1', value=13, weight=3),
        fragment(head='west', part=0, shipment='west-0', value=18, weight=1),
        fragment(head='west', part=1, shipment='west-1', value=26, weight=3),
    ]


class TestAddressExactReduction(unittest.TestCase):
    def test_canonical_fixtures_give_expected_gains(self):
        report = inspect(layout(), decode(*canon_records()).rows)
        self.assertEqual(report.patch(), {'east': 12, 'west': 24})
        east, west = report.heads
        self.assertEqual((east.addresses, east.totals), (2, east.totals))
        self.assertEqual(east.totals.describe(),
                         {'numerator': 48, 'denominator': 4, 'live': 2})
        self.assertEqual(west.totals.describe(),
                         {'numerator': 96, 'denominator': 4, 'live': 2})

    def test_identical_retransmission_under_new_shipment_counts_once(self):
        rows = decode(*canon_records(), *canon_records()).rows
        # The second copy keeps the same shipment ids/digests (exact repeat).
        report = inspect(layout(), rows)
        self.assertEqual(report.patch(), {'east': 12, 'west': 24})
        for head in report.heads:
            self.assertEqual(head.totals.live, 2)
            self.assertEqual(head.addresses, 2)
            self.assertEqual(head.conflicts, ())

        # Same positions, identical readings/weights, but NEW shipment numbers:
        # address dedup still reads every physical slot exactly once.
        resends = [fragment(head=r['head'], part=r['part'],
                           shipment=f"{r['shipment']}-again",
                           value=r['slots'][0][1], weight=r['slots'][0][2])
                  for r in canon_records()]
        report2 = inspect(layout(), decode(*canon_records(), *resends).rows)
        self.assertEqual(report2.patch(), {'east': 12, 'west': 24})
        for head in report2.heads:
            self.assertEqual(head.totals.describe()['live'], 2)
            self.assertEqual(head.conflicts, ())

    def test_split_part_across_uploads_merges_by_address(self):
        # The real sweep records each carry a live slot at index 0 and a
        # mask-closed slot at index 1. Split every slot into its own upload
        # record (same head/part, new shipment) and import in shuffled order.
        split = []
        for frag in samples().rows:
            wire = frag.wire()
            for slot in wire['slots']:
                split.append({
                    'head': wire['head'],
                    'generation': wire['generation'],
                    'part': wire['part'],
                    'shipment': f"split-{wire['shipment']}-i{slot[0]}",
                    'slots': [slot],
                })
        self.assertEqual(len(split), 8)
        ordered = decode(*split).rows
        shuffled = [ordered[5], ordered[0], ordered[7], ordered[2],
                    ordered[4], ordered[1], ordered[6], ordered[3]]
        report = inspect(layout(), shuffled)
        self.assertEqual(report.patch(), {'east': 12, 'west': 24})
        for head in report.heads:
            self.assertEqual(head.addresses, 2)
            self.assertEqual(head.totals.denominator, 4)

    def test_conflicting_same_address_blocks_head_with_reason(self):
        rows = decode(
            fragment(head='east', part=0, shipment='first', value=9, weight=1),
            fragment(head='east', part=0, shipment='late', value=10, weight=1),
            fragment(head='east', part=1, shipment='east-1', value=13, weight=3),
            fragment(head='west', part=0, shipment='west-0', value=18, weight=1),
            fragment(head='west', part=1, shipment='west-1', value=26, weight=3),
        ).rows
        report = inspect(layout(), rows)
        east, west = report.heads
        self.assertEqual(east.status, 'conflict')
        self.assertIsNone(east.gain)
        self.assertEqual(len(east.conflicts), 1)
        conflict = east.conflicts[0]
        self.assertEqual(conflict['address'], 'east:0:0')
        self.assertEqual([item['value'] for item in conflict['evidence']], [9, 10])
        self.assertEqual([item['shipments'] for item in conflict['evidence']],
                         [['first'], ['late']])
        # The other probe is independently ready.
        self.assertEqual(west.status, 'ready')
        self.assertEqual(west.gain, 24)
        self.assertEqual(report.patch(), {'west': 24})
        self.assertEqual(report.conflict_heads(), ('east',))

    def test_weight_conflict_is_also_conflict(self):
        rows = decode(
            fragment(head='east', part=0, shipment='a', value=9, weight=1),
            fragment(head='east', part=0, shipment='b', value=9, weight=2),
            fragment(head='east', part=1, shipment='c', value=13, weight=3),
        ).rows
        east = inspect(layout(), rows).heads[0]
        self.assertEqual(east.status, 'conflict')
        self.assertEqual(len(east.conflicts[0]['evidence']), 2)

    def test_order_independence_with_duplicates_and_conflicts(self):
        base = decode(*canon_records()).rows
        extra = decode(
            fragment(head='west', part=1, shipment='west-1-resend', value=26, weight=3),
            fragment(head='east', part=0, shipment='east-0-resend', value=9, weight=1),
        ).rows
        noisy = list(base) + list(extra)
        reversed_rows = list(reversed(noisy))
        first = inspect(layout(), noisy)
        second = inspect(layout(), reversed_rows)
        self.assertEqual(first.describe(), second.describe())
        self.assertEqual(first.patch(), {'east': 12, 'west': 24})

    def test_historical_generation_cannot_fill_missing_part(self):
        rows = decode(
            fragment(head='east', part=0, shipment='current', value=9, weight=1),
            fragment(head='east', part=1, shipment='history', generation='field-6',
                     value=13, weight=3),
        ).rows
        east = inspect(layout(), rows).heads[0]
        self.assertEqual(east.status, 'missing-fragments')
        self.assertEqual(east.missing, (1,))

    def test_rounding_clamp_and_min_live_still_apply_to_unique_slots(self):
        # Two unique east addresses with extreme readings -> rounded then
        # clamped to the hardware range; one unique live slot is below min_live.
        rows = decode(
            fragment(head='east', part=0, shipment='p0', value=100, weight=1),
            fragment(head='east', part=1, shipment='p1', value=120, weight=1),
        ).rows
        east = inspect(layout(), rows).heads[0]
        self.assertEqual(east.status, 'ready')
        self.assertEqual(east.gain, 64)
        self.assertTrue(east.clipped)

        sparse = decode(
            fragment(head='east', part=0, shipment='p0', value=10, weight=1),
            fragment(head='east', part=1, shipment='p1-masked', mask=0),
        ).rows
        east2 = inspect(layout(), sparse).heads[0]
        # Part 1 has no valid slot at all -> missing-fragments, not a sample
        # count relaxation.
        self.assertEqual(east2.status, 'missing-fragments')
        self.assertEqual(east2.missing, (1,))


if __name__ == '__main__':
    unittest.main()
