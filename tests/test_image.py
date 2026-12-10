from pathlib import Path
import tempfile
import unittest
from zlib import crc32
from gainbench.image.service import build, export, from_inspection, load, verify, with_patch
from gainbench.layout.parse import parse_layout
from gainbench.reduction.service import inspect
from sample import layout, samples


class TestImage(unittest.TestCase):
    def test_build_reference_image(self):
        spec = layout()
        report = inspect(spec, samples().rows)
        payload, profile = from_inspection(spec, report)
        self.assertEqual(payload[:4], b'DPG1')
        self.assertEqual(profile.gains, {'east': 12, 'west': 24})

    def test_corruption_rejected(self):
        spec = layout()
        data, _ = build(spec, spec.factory_image())
        damaged = data[:-4] + bytes(4)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            verify(damaged, spec)

    def test_resealed_extra_bytes_rejected(self):
        spec = layout()
        original, _ = build(spec, spec.factory_image())
        extra = original[:-4] + b'extra'
        payload = extra + crc32(extra).to_bytes(4, 'big')
        with self.assertRaisesRegex(ValueError, 'extra bytes'):
            verify(payload, spec)

    def test_wrong_generation_rejected(self):
        spec = layout()
        data, _ = build(spec, spec.factory_image())
        revised = parse_layout({**spec.describe(), 'generation': 'field-9'})
        with self.assertRaisesRegex(ValueError, 'different device layout'):
            verify(data, revised)

    def test_export_and_reopen(self):
        spec = layout()
        payload, expected = build(spec, {'east': -12, 'west': 24})
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'sub' / 'unit.img'
            export(path, payload, spec)
            self.assertEqual(load(path, spec), (payload, expected))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_patch_retains_unaffected_head(self):
        spec = layout()
        _, original = build(spec, spec.factory_image())
        _, patched = with_patch(spec, original, {'east': 12})
        self.assertEqual(patched.gains, {'east': 12, 'west': 3})
        self.assertNotEqual(original.digest, patched.digest)

    def test_bound_on_binary_size(self):
        with self.assertRaisesRegex(ValueError, 'oversized'):
            verify(bytes(2049), layout())
