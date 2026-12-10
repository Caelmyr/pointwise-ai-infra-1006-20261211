from pathlib import Path
import tempfile
import unittest
from gainbench.controller.service import Controller
from gainbench.image.service import build
from sample import layout


class TestController(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.spec = layout()
        self.path = Path(directory.name) / 'registers.sqlite'
        self.unit = Controller(self.path, self.spec)
        self.payload, self.profile = build(self.spec, {'east': 12, 'west': 24})

    def test_provision_is_idempotent(self):
        initial = self.unit.provision('first')
        again = self.unit.provision('second')
        self.assertEqual(initial, again)
        self.assertEqual(initial.gains, self.spec.factory_image())

    def test_flash_returns_consumed_revision(self):
        self.unit.provision('first')
        receipt = self.unit.flash(self.payload, 0, 'run')
        self.assertTrue(self.unit.state().spent)
        self.assertEqual(receipt.revision, 1)
        self.assertEqual(receipt.digest, self.profile.digest)

    def test_one_flash_per_window_across_reopen(self):
        self.unit.provision('first')
        self.unit.flash(self.payload, 0, 'run')
        opened = Controller(self.path, self.spec)
        with self.assertRaisesRegex(ValueError, 'already used'):
            opened.flash(self.payload, 1, 'again')
        self.assertEqual(opened.state().gains, {'east': 12, 'west': 24})

    def test_revision_guard_preserves_available_write(self):
        self.unit.provision('first')
        with self.assertRaisesRegex(ValueError, 'revision changed'):
            self.unit.flash(self.payload, 1, 'race')
        self.assertFalse(self.unit.state().spent)
        self.assertEqual(self.unit.history(), [])

    def test_reopen_new_window_after_flash(self):
        self.unit.provision('first')
        self.unit.flash(self.payload, 0, 'run')
        state = self.unit.roll('second')
        self.assertFalse(state.spent)
        self.assertEqual(state.revision, 1)
        self.assertEqual(state.gains, {'east': 12, 'west': 24})

    def test_old_window_cannot_be_reused(self):
        self.unit.provision('first')
        self.unit.roll('second')
        with self.assertRaisesRegex(ValueError, 'already been opened'):
            self.unit.roll('first')
        self.assertEqual(self.unit.state().window, 'second')

    def test_history_keeps_write_order(self):
        self.unit.provision('first')
        self.unit.flash(self.payload, 0, 'run')
        self.unit.roll('second')
        self.unit.flash(self.payload, 1, 'second-run')
        rows = self.unit.history()
        self.assertEqual([row['window'] for row in rows], ['second', 'first'])
        self.assertEqual([row['revision'] for row in rows], [2, 1])
