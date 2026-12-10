import json
import unittest

from gainbench.frames.service import MAX_LINE, classify, parse_lines, summarize
from sample import decode, fragment, layout, samples


class TestFrame(unittest.TestCase):
    def test_masked_payload_does_not_get_parsed(self):
        row = fragment(value={'bad': 'data'}, weight=None, mask=0)
        masked = decode(row).rows[0].slots[0]
        self.assertEqual(masked.wire(), [0, 0, 0, 0])
        self.assertFalse(masked.live)

    def test_duplicate_slot_rejected(self):
        row = fragment()
        row['slots'] += [[0, 5, 1, 1]]
        with self.assertRaisesRegex(ValueError, 'duplicate slot'):
            decode(row)

    def test_hash_canonicalizes_transport_slots(self):
        row = fragment()
        row['slots'] += [[1, 'defect', 0, 0]]
        shuffled = {**row, 'slots': [[1, None, None, 0], row['slots'][0]]}
        original, other = decode(row, shuffled).rows
        self.assertEqual(original.digest, other.digest)

    def test_live_requires_positive_weight(self):
        for invalid in (0, -1, None, True):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'positive'):
                decode(fragment(weight=invalid))

    def test_transport_tracks_physical_line_number(self):
        with self.assertRaisesRegex(ValueError, 'line 3'):
            parse_lines([json.dumps(fragment()), '\n', '{'], layout())

    def test_size_limit(self):
        with self.assertRaisesRegex(ValueError, 'transport limit'):
            parse_lines([' ' * (MAX_LINE + 1)], layout())

    def test_observe_stale_and_masked_rows(self):
        batch = decode(fragment(generation='past'), fragment(mask=0))
        self.assertEqual(summarize(batch, 'field-7')['padding_only'], 1)
        self.assertEqual(summarize(batch, 'field-7')['stale'], 1)
        self.assertEqual(len(list(classify(batch, 'field-7'))), 1)

    def test_mixed_fixture_has_both_heads(self):
        batch = samples()
        self.assertEqual(batch.heads(), ['east', 'west'])
        self.assertEqual(len(batch.rows), 4)
