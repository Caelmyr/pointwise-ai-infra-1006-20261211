import unittest
from gainbench.layout.parse import parse_layout
from gainbench.layout.service import manifest, overlay, require_exact_image, same_layout, token
from sample import layout


class TestLayout(unittest.TestCase):
    def test_factory_image(self):
        self.assertEqual(layout().factory_image(), {'east': 2, 'west': 3})
        self.assertEqual(layout().head('east').capacity, 4)

    def test_fingerprint_order(self):
        original = layout()
        document = original.describe()
        document['heads'].reverse()
        self.assertEqual(manifest(original), manifest(parse_layout(document)))

    def test_duplicate_head(self):
        document = layout().describe()
        document['heads'].append(document['heads'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate head'):
            parse_layout(document)

    def test_gain_bounds(self):
        for gain in (65, -65, True, '3'):
            with self.subTest(gain=gain), self.assertRaises(ValueError):
                layout().head('east').gain(gain)

    def test_image_scope(self):
        with self.assertRaisesRegex(ValueError, 'scope mismatch'):
            require_exact_image(layout(), {'east': 2, 'north': 7})

    def test_overlay_preserves_other_head(self):
        spec = layout()
        original = spec.factory_image()
        self.assertEqual(overlay(spec, original, {'east': 12}), {'east': 12, 'west': 3})
        self.assertEqual(original['east'], 2)

    def test_layout_identity(self):
        spec = layout()
        code = manifest(spec)['layout_id']
        same_layout(spec, spec.serial, code)
        with self.assertRaisesRegex(ValueError, 'different'):
            same_layout(spec, 'foreign', code)

    def test_identifier_requires_token(self):
        for value in ('', '/rack', '设备', None, 'rack key'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                token(value, 'serial')
