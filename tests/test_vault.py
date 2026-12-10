import tempfile
from pathlib import Path
import unittest
from gainbench.layout.parse import parse_layout
from gainbench.vault.service import open_vault
from sample import decode, fragment, layout, samples


class TestVault(unittest.TestCase):
    def test_repeated_shipment_is_idempotent(self):
        with open_vault(':memory:', layout()) as vault:
            self.assertEqual(vault.append(samples()).inserted, 4)
            self.assertEqual(vault.append(samples()).repeated, 4)
            self.assertEqual(len(list(vault.fragments())), 4)

    def test_conflict_rolls_back_upload(self):
        with open_vault(':memory:', layout()) as vault:
            vault.append(decode(fragment()))
            extra = fragment(shipment='extra')
            with self.assertRaisesRegex(ValueError, 'conflicting reuse'):
                vault.append(decode(extra, fragment(value=13)))
            self.assertEqual(len(vault.journal()), 1)
            self.assertEqual(len(vault.uploads()), 1)

    def test_reopen_after_save(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'transport.sqlite'
            with open_vault(path, layout()) as vault:
                vault.append(samples())
            with open_vault(path, layout()) as reopened:
                self.assertEqual(len(list(reopened.fragments('west'))), 2)
                self.assertEqual(reopened.uploads()[0]['seen'], 4)

    def test_stale_is_counted_and_not_persisted(self):
        with open_vault(':memory:', layout()) as vault:
            mark = vault.append(decode(fragment(generation='old')))
            self.assertEqual(mark.stale, 1)
            self.assertFalse(vault.journal())
            self.assertEqual(vault.uploads()[0]['stale'], 1)

    def test_journal_resume(self):
        with open_vault(':memory:', layout()) as vault:
            vault.append(samples())
            first, = vault.journal(limit=1)
            remainder = vault.journal(after=first['sequence'])
            self.assertEqual([row['shipment'] for row in remainder], ['east-1', 'west-0', 'west-1'])

    def test_journal_validates_page(self):
        with open_vault(':memory:', layout()) as vault:
            with self.assertRaisesRegex(ValueError, 'page'):
                vault.journal(after=-1)

    def test_generation_isolation(self):
        original = layout()
        next_spec = parse_layout({**original.describe(), 'generation': 'field-8'})
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'transport.sqlite'
            with open_vault(path, original) as vault:
                vault.append(samples())
            with open_vault(path, next_spec) as next_vault:
                self.assertEqual(next_vault.journal(), [])
                self.assertEqual(next_vault.uploads(), [])
