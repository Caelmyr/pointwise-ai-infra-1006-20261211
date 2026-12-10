from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from gainbench.__main__ import main
from gainbench.app import Application
from gainbench.diagnostics.service import bench_series, delivery_matrix, gain_repeatability
from gainbench.frames.service import record_preview, transport_coverage
from gainbench.image.service import build, describe_write_impact, transport_header, verify_controller_copy
from gainbench.layout.parse import parse_layout
from gainbench.layout.service import compare_layouts, controller_bounds, slot_address
from gainbench.reduction.service import compare_gains, frame_quality, inspect
from sample import FIXTURES, decode, fragment, layout, samples


class TestMaintenance(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.spec = layout()
        self.layout_path = FIXTURES / 'survey.json'
        self.app = Application(self.layout_path, self.root / 'state')

    def invoke(self, *arguments):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main(['--state', str(self.root / 'state'), '--layout', str(self.layout_path), *arguments])
        output = stdout if status == 0 else stderr
        return status, json.loads(output.getvalue())

    def test_compare_reconfigured_layout(self):
        alternate = self.spec.describe()
        alternate['generation'] = 'field-8'
        alternate['heads'][0]['factory_gain'] = 9
        alternate['heads'][1]['head'] = 'south'
        comparison = compare_layouts(self.spec, parse_layout(alternate))
        self.assertTrue(comparison['same_device'])
        self.assertTrue(comparison['generation_changed'])
        self.assertFalse(comparison['image_compatible'])
        self.assertEqual(comparison['added'], ['south'])
        self.assertEqual(comparison['retired'], ['west'])
        self.assertEqual(comparison['reconfigured'], {'east': {'factory_gain': [2, 9]}})

    def test_inspector_resolves_flat_address(self):
        self.assertEqual(slot_address(self.spec, 'east', 3), {'head': 'east', 'part': 1, 'index': 1})
        self.assertEqual(controller_bounds(self.spec)['maximum_slots'], 8)
        with self.assertRaisesRegex(ValueError, 'outside head'):
            slot_address(self.spec, 'east', 4)

    def test_coverage_distinguishes_padding_and_history(self):
        records = decode(fragment(), fragment(part=1, shipment='old', generation='field-6'),
                         fragment(part=1, shipment='masked', mask=0))
        report = transport_coverage(self.spec, records.rows)
        self.assertEqual(report['historical_fragments'], 1)
        east = report['heads']['east']
        self.assertEqual(east['active_addresses'], 1)
        self.assertEqual(east['holes'], {0: [1], 1: [0, 1]})
        west = report['heads']['west']
        self.assertEqual(west['active_addresses'], 0)
        self.assertEqual(west['capacity'], 4)

    def test_preview_caps_rows_and_omits_masked_payload(self):
        records = decode(fragment(mask=0), fragment(shipment='next'))
        preview = record_preview(records, 'field-7', limit=1)
        self.assertEqual(preview['omitted'], 1)
        self.assertEqual(preview['preview'][0]['shipment'], 'sensor')
        self.assertEqual(preview['preview'][0]['live_addresses'], [])
        self.assertTrue(preview['preview'][0]['matches_generation'])

    def test_quality_separates_staged_and_ready(self):
        partial = inspect(self.spec, samples().rows[:-1])
        quality = frame_quality(partial)
        self.assertEqual(quality['states'], {'ready': 1, 'missing-fragments': 1})
        self.assertEqual(quality['observed_weight'], 5)
        self.assertEqual(quality['live_samples'], 3)
        self.assertEqual(quality['clipped_heads'], [])
        east, west = compare_gains(partial, self.spec.factory_image())
        self.assertEqual(east, {'head': 'east', 'active': 2, 'observed': 12, 'delta': 10})
        self.assertEqual(west, {'head': 'west', 'active': 3, 'observed': None, 'delta': None})

    def test_write_impact_ties_to_real_payload(self):
        start = self.spec.factory_image()
        after = {'east': 12, 'west': 24}
        payload, profile = build(self.spec, after)
        audit = describe_write_impact(self.spec, payload, start, 20)
        self.assertFalse(audit['same_bytes'])
        self.assertEqual(audit['captured_digest'], profile.digest)
        self.assertEqual(audit['changed_heads']['east']['delta'], 10)
        self.assertFalse(audit['changed_heads']['east']['large_change'])
        self.assertTrue(audit['changed_heads']['west']['large_change'])
        self.assertEqual(transport_header(payload, self.spec)['payload_bytes'], len(payload))

    def test_readback_matches_serialized_image(self):
        payload, profile = build(self.spec, {'east': 12, 'west': 24})
        self.app.provision('first')
        path = self.root / 'image.img'
        path.write_bytes(payload)
        self.app.activate(path, 0, 'once')
        state = self.app.device()
        self.assertEqual(state['image_digest'], profile.digest)
        recovered, _ = build(self.spec, state['gains'])
        comparison = verify_controller_copy(payload, recovered, self.spec)
        self.assertTrue(comparison['same_bytes'])
        self.assertEqual(comparison['changed_heads'], {})

    def test_no_write_without_complete_sweep(self):
        self.app.provision('first')
        self.app.load(FIXTURES / 'sweep-first.jsonl')
        path = self.root / 'image.img'
        code, result = self.invoke('assemble', str(path))
        self.assertEqual(code, 2)
        self.assertIn('incomplete: west', result['error'])
        self.assertFalse(path.exists())
        self.assertEqual(self.app.device()['gains'], self.spec.factory_image())
        self.app.load(FIXTURES / 'sweep-return.jsonl')
        code, result = self.invoke('assemble', str(path))
        self.assertEqual(code, 0)
        self.assertEqual(result['gains'], {'east': 12, 'west': 24})
        self.assertTrue(path.exists())

    def test_window_audit_includes_wait_window(self):
        self.app.provision('wait')
        self.app.roll('write')
        self.app.load(FIXTURES / 'calibration.jsonl')
        path = self.root / 'new.img'
        self.app.assemble(path)
        receipt = self.app.activate(path, 0, 'q1')
        self.app.roll('after')
        state = self.app.windows()
        self.assertEqual(state['current_revision'], 1)
        wait, wrote, after = state['windows']
        self.assertEqual(wait['starting_revision'], 0)
        self.assertIsNone(wait['write'])
        self.assertIsNone(after['write'])
        self.assertFalse(wrote['open'])
        self.assertEqual(wrote['write'], receipt)
        self.assertEqual(after['starting_revision'], 1)
        self.assertTrue(after['open'])

    def test_dropped_part_matrix_isolates_other_head(self):
        result = delivery_matrix(self.spec, 'east')
        self.assertEqual(result['head'], 'east')
        self.assertEqual(len(result['drop_cases']), 2)
        for part, case in enumerate(result['drop_cases']):
            self.assertEqual(case['dropped'], part)
            self.assertEqual(case['missing'], [part])
            self.assertEqual(case['readiness'], 'missing-fragments')
            self.assertEqual(case['other_ready'], ['west'])

    def test_bench_series_sizes_and_sweeps(self):
        result = bench_series(self.spec, 1, 3, 1)
        self.assertEqual([entry['records'] for entry in result['timings']], [4, 8, 16])
        self.assertTrue(all(entry['peak_bytes'] > 0 for entry in result['timings']))
        sweeps = gain_repeatability(self.spec, 19, 4)
        self.assertEqual(set(sweeps), {'east', 'west'})
        for report in sweeps.values():
            self.assertEqual(report['sweeps'], 4)
            self.assertLessEqual(report['minimum'], report['maximum'])

    def test_cli_missing_revision_short_circuit(self):
        self.app.provision('current')
        path = self.root / 'ready.img'
        self.app.load(FIXTURES / 'calibration.jsonl')
        self.app.assemble(path)
        status, result = self.invoke('activate', str(path), '--expected-revision', '3', '--label', 'probe')
        self.assertEqual(status, 2)
        self.assertIn('revision changed', result['error'])
        self.assertFalse(self.app.device()['spent'])
        self.assertEqual(self.app.history()['writes'], [])

    def test_journal_persisted_across_app_instances(self):
        self.app.load(FIXTURES / 'sweep-first.jsonl')
        before = self.app.journal(limit=2)['fragments']
        self.assertEqual([entry['shipment'] for entry in before], ['east-0', 'east-1'])
        status, output = self.invoke('journal', '--after', str(before[-1]['sequence']))
        self.assertEqual(status, 0)
        self.assertEqual(len(output['fragments']), 1)
        self.assertEqual(output['fragments'][0]['shipment'], 'west-0')

    def test_current_window_can_be_reopened_without_reset(self):
        self.app.provision('shift-7')
        self.app.load(FIXTURES / 'calibration.jsonl')
        path = self.root / 'image.img'
        self.app.assemble(path)
        self.app.activate(path, 0, 'done')
        self.assertEqual(self.app.roll('shift-7'), self.app.device())
        self.assertTrue(self.app.device()['spent'])
        self.assertEqual(len(self.app.history()['writes']), 1)

    def test_preview_cli_does_not_store_shipments(self):
        code, result = self.invoke('preview', str(FIXTURES / 'calibration.jsonl'), '--limit', '2')
        self.assertEqual(code, 0)
        self.assertEqual(len(result['preview']), 2)
        self.assertEqual(result['omitted'], 2)
        self.assertEqual(self.app.journal(), {'fragments': []})
