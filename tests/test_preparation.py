import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from gainbench.__main__ import main
from gainbench.app import Application
from gainbench.image.service import build, export
from sample import FIXTURES, layout


class PreparationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.layout_path = FIXTURES / 'survey.json'
        self.state = self.root / 'state'
        self.app = Application(self.layout_path, self.state)
        self.spec = layout()
        self.canonical = {'east': 12, 'west': 24}

    def invoke(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(['--state', str(self.state), '--layout', str(self.layout_path),
                           *arguments])
        output = stdout if status == 0 else stderr
        try:
            return status, json.loads(output.getvalue().strip().splitlines()[-1])
        except json.JSONDecodeError:
            return status, {'raw': output.getvalue()}

    def load_sweep(self, app=None):
        app = app or self.app
        app.provision('maint')
        app.load(FIXTURES / 'sweep-first.jsonl')
        app.load(FIXTURES / 'sweep-return.jsonl')

    def test_prepare_blocked_until_both_heads_ready(self):
        self.app.provision('maint')
        self.app.load(FIXTURES / 'sweep-first.jsonl')
        with self.assertRaisesRegex(ValueError, 'incomplete: west'):
            self.app.prepare(label='early-attempt', prep_id='p-early')
        self.assertEqual(self.app.plans.list(), [])
        # The reserved window still has its opportunity.
        self.assertTrue(self.app.device()['spent'] is False)

    def test_prep_activate_then_retry_is_idempotent_across_restart(self):
        self.load_sweep()
        prepared = self.app.prepare(label='dual', prep_id='correct-dual')
        self.assertEqual(prepared['preparation']['window'], 'maint')
        self.assertEqual(prepared['preparation']['base_revision'], 0)
        self.assertEqual(prepared['preparation']['digest'],
                         '80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f')

        first = self.app.activate_preparation('correct-dual')
        self.assertFalse(first['replayed'])
        self.assertEqual(first['receipt'], {
            'revision': 1, 'window': 'maint',
            'digest': '80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f',
            'label': 'dual',
        })
        self.assertEqual(first['device']['gains'], self.canonical)

        # Simulate a process restart: brand-new Application/Controller/PlanService
        # against the same SQLite directory.
        restarted = Application(self.layout_path, self.state)
        again = restarted.activate_preparation('correct-dual')
        self.assertTrue(again['replayed'])
        self.assertEqual(again['receipt'], first['receipt'])
        self.assertEqual(restarted.controller.history(), [first['receipt']])
        orders = restarted.preparations()['preparations']
        self.assertEqual([(p['prep_id'], p['status'], p['receipt_revision']) for p in orders],
                         [('correct-dual', 'consumed', 1)])
        # A third retry through the CLI-shaped dispatch also stays idempotent.
        status, doc = self.invoke('activate', '--prep', 'correct-dual')
        self.assertEqual(status, 0, doc)
        self.assertTrue(doc['replayed'])
        self.assertEqual(doc['receipt']['revision'], 1)
        self.assertEqual(self.app.controller.history(), [first['receipt']])

    def test_unwritten_old_prep_rejected_after_window_change_but_new_window_works(self):
        self.load_sweep()
        old = self.app.prepare(label='old-order', prep_id='old-pending')['preparation']
        self.assertEqual((old['window'], old['base_revision']), ('maint', 0))
        # Actual window switch; revision stays 0 because the old prep never wrote.
        self.app.roll('next-window')
        restarted = Application(self.layout_path, self.state)
        state = restarted.device()
        self.assertEqual((state['window'], state['revision'], state['spent']),
                         ('next-window', 0, False))

        with self.assertRaisesRegex(ValueError, "stale preparation old-pending.*'maint'.*'next-window'"):
            restarted.activate_preparation('old-pending')
        self.assertEqual(restarted.controller.history(), [])

        fresh = restarted.prepare(label='fresh', prep_id='new-in-window')
        self.assertEqual(fresh['preparation']['window'], 'next-window')
        self.assertEqual(fresh['preparation']['base_revision'], 0)
        result = restarted.activate_preparation('new-in-window')
        self.assertFalse(result['replayed'])
        self.assertEqual(result['receipt']['window'], 'next-window')
        self.assertEqual(result['receipt']['revision'], 1)
        self.assertEqual(result['device']['gains'], self.canonical)
        ledger = restarted.windows()
        windows = {w['window']: w for w in ledger['windows']}
        self.assertIsNone(windows['maint']['write'])
        self.assertEqual(windows['next-window']['write']['revision'], 1)

    def test_consumed_prep_replay_after_window_roll_returns_original_receipt(self):
        self.load_sweep()
        self.app.prepare(label='dual', prep_id='done-order')
        receipt = self.app.activate_preparation('done-order')['receipt']
        self.app.roll('later-window')
        restarted = Application(self.layout_path, self.state)
        replay = restarted.activate_preparation('done-order')
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['receipt'], receipt)
        self.assertEqual(replay['receipt']['window'], 'maint')
        # No write happened in the new window.
        self.assertEqual(restarted.controller.history(), [receipt])
        device = restarted.device()
        self.assertEqual((device['window'], device['revision'], device['gains']),
                         ('later-window', 1, self.canonical))

    def test_same_prep_id_cannot_pin_inconsistent_content(self):
        self.load_sweep()
        self.app.prepare(label='dual', prep_id='pinned')
        factory_path = self.root / 'factory.img'
        _payload, profile = build(self.spec, self.spec.factory_image())
        export(factory_path, _payload, self.spec)
        self.assertNotEqual(profile.digest,
                            '80d746f3784578edf885c529dbdecd608f1f5c293affd18860b0f8c4cf30335f')
        with self.assertRaisesRegex(ValueError, 'content mismatch'):
            self.app.activate_preparation('pinned', str(factory_path))
        with self.assertRaisesRegex(ValueError, 'already used for different content'):
            self.app.prepare(label='changed', prep_id='pinned', image=str(factory_path))
        # The correct content still activates.
        result = self.app.activate_preparation('pinned')
        self.assertFalse(result['replayed'])
        self.assertEqual(result['receipt']['revision'], 1)

    def test_prepare_id_is_idempotent_for_identical_issue(self):
        self.load_sweep()
        first = self.app.prepare(label='dual', prep_id='same-id')
        second = self.app.prepare(label='dual', prep_id='same-id')
        self.assertTrue(first['created'])
        self.assertFalse(second['created'])
        self.assertEqual(first['preparation']['digest'], second['preparation']['digest'])
        self.assertEqual(len(self.app.plans.list()), 1)

    def test_cli_headline_flow_and_readiness(self):
        status, doc = self.invoke('provision', 'cli-maint')
        self.assertEqual(status, 0, doc)
        status, doc = self.invoke('load', str(FIXTURES / 'sweep-first.jsonl'))
        self.assertEqual(status, 0, doc)
        status, readiness = self.invoke('readiness')
        self.assertEqual(status, 0, readiness)
        self.assertFalse(readiness['ready'])
        self.assertEqual(readiness['delivery']['state'], 'incomplete')
        status, doc = self.invoke('load', str(FIXTURES / 'sweep-return.jsonl'))
        self.assertEqual(status, 0, doc)
        status, prep = self.invoke('prepare', '--label', 'cli-dual', '--id', 'cli-dual-01',
                                   '--out', str(self.root / 'cli.img'))
        self.assertEqual(status, 0, prep)
        self.assertTrue((self.root / 'cli.img').exists())
        status, act = self.invoke('activate', '--prep', 'cli-dual-01')
        self.assertEqual(status, 0, act)
        self.assertFalse(act['replayed'])
        self.assertEqual(act['receipt']['revision'], 1)
        status, retry = self.invoke('activate', '--prep', 'cli-dual-01')
        self.assertEqual(status, 0, retry)
        self.assertTrue(retry['replayed'])
        self.assertEqual(retry['receipt'], act['receipt'])
        status, device = self.invoke('device')
        self.assertEqual(status, 0, device)
        self.assertEqual(device['gains'], self.canonical)
        self.assertTrue(device['spent'])
        status, readiness = self.invoke('readiness')
        self.assertEqual(status, 0, readiness)
        self.assertEqual(readiness['delivery']['state'], 'delivered')
        status, listings = self.invoke('preparations')
        self.assertEqual(status, 0, listings)
        self.assertEqual(listings['preparations'][0]['prep_id'], 'cli-dual-01')

    def test_cli_legacy_activate_still_works_without_prep(self):
        self.app.provision('legacy')
        self.app.load(FIXTURES / 'calibration.jsonl')
        image = self.root / 'legacy.img'
        self.app.assemble(image)
        status, receipt = self.invoke('activate', str(image), '--expected-revision', '0',
                                      '--label', 'legacy-run')
        self.assertEqual(status, 0, receipt)
        self.assertEqual(receipt['revision'], 1)
        self.assertEqual(self.invoke('device')[1]['gains'], self.canonical)

    def test_unknown_prep_is_a_cli_error(self):
        self.app.provision('w')
        status, doc = self.invoke('activate', '--prep', 'does-not-exist')
        self.assertEqual(status, 2)
        self.assertIn('unknown preparation', doc['error'])


if __name__ == '__main__':
    unittest.main()
