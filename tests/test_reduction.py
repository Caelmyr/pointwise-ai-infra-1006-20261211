import unittest
from gainbench.reduction.mean import nearest_even
from gainbench.reduction.service import compare, inspect, require_full, unbounded
from sample import decode, fragment, layout, samples


class TestReduction(unittest.TestCase):
    def test_default_reference(self):
        snapshot = inspect(layout(), samples().rows)
        self.assertEqual(require_full(layout(), snapshot), {'east': 12, 'west': 24})
        self.assertEqual(snapshot.heads[0].totals.denominator, 4)

    def test_round_ties_without_float(self):
        for numerator, expected in [(25, 12), (27, 14), (-25, -12), (-27, -14)]:
            with self.subTest(numerator=numerator):
                self.assertEqual(nearest_even(numerator, 2), expected)

    def test_empty_and_masked_degenerate(self):
        # Two transport fragments cover east parts 0 and 1, but every slot is
        # mask-closed: a part with no current valid slot has not arrived.
        rows = decode(fragment(mask=0), fragment(part=1, shipment='next', mask=0)).rows
        first, second = inspect(layout(), rows).heads
        self.assertEqual(first.status, 'missing-fragments')
        self.assertEqual(first.missing, (0, 1))
        self.assertEqual(first.addresses, 0)
        self.assertEqual(second.status, 'missing-fragments')
        self.assertEqual(second.missing, (0, 1))
        self.assertIsNone(first.gain)

    def test_masked_part_then_live_part_arrives(self):
        rows = decode(
            fragment(mask=0),
            fragment(part=1, shipment='next', value=13, weight=3),
        ).rows
        east, west = inspect(layout(), rows).heads
        self.assertEqual(east.status, 'missing-fragments')
        self.assertEqual(east.missing, (0,))
        self.assertEqual(east.addresses, 1)
        self.assertEqual(west.missing, (0, 1))

    def test_order_and_retransmission(self):
        original = samples().rows
        shuffled = [original[2], original[0], original[3], original[1], original[2]]
        same = compare(inspect(layout(), original), inspect(layout(), shuffled))
        self.assertTrue(same['same'])
        self.assertEqual(inspect(layout(), shuffled).shipments, 4)

    def test_throttle_to_hardware_range(self):
        rows = decode(fragment(value=100), fragment(part=1, shipment='next', value=120)).rows
        report = inspect(layout(), rows)
        self.assertEqual(report.patch(), {'east': 64})
        self.assertEqual(unbounded(report, 'east'), 110)
        self.assertTrue(report.heads[0].clipped)

    def test_stale_cannot_finish_second_part(self):
        current, past = decode(fragment(), fragment(part=1, shipment='old', generation='field-6')).rows
        report = inspect(layout(), [current, past])
        self.assertEqual(report.heads[0].missing, (1,))
        self.assertEqual(report.patch(), {})

    def test_incomplete_cannot_produce_full_gain_set(self):
        report = inspect(layout(), samples().rows[:-1])
        self.assertEqual(report.patch(), {'east': 12})
        with self.assertRaisesRegex(ValueError, 'incomplete: west'):
            require_full(layout(), report)
