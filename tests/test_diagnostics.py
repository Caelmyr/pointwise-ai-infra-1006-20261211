import unittest
from gainbench.diagnostics.scenarios import calibration_rows, padding_sample, partition, percentile
from gainbench.diagnostics.service import bench, replay
from sample import layout


class TestDiagnostics(unittest.TestCase):
    def test_sample_generator_reproducibility(self):
        spec = layout()
        a = list(calibration_rows(spec, seed=7))
        b = list(calibration_rows(spec, seed=7))
        c = list(calibration_rows(spec, seed=8))
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_sampling_identifiers_do_not_repeat(self):
        rows = list(calibration_rows(layout(), cycles=4))
        self.assertEqual(len({row['shipment'] for row in rows}), 16)

    def test_padding_does_not_mutate_original(self):
        original = next(calibration_rows(layout()))
        patched = padding_sample(original, 0)
        self.assertEqual(original['slots'][0][3], 1)
        self.assertEqual(patched['slots'][-1][3], 0)

    def test_partition_preserves_tail(self):
        self.assertEqual(list(partition([1, 2, 3, 4, 5], 2)), [[1, 2], [3, 4], [5]])

    def test_nearest_rank_p95(self):
        self.assertEqual(percentile(list(range(20)), 95, 100), 18)
        self.assertEqual(percentile([10], 95, 100), 10)

    def test_replay_parity_across_seed(self):
        for seed in (3, 17):
            with self.subTest(seed=seed):
                result = replay(layout(), 3, seed)
                self.assertEqual(result, {'trials': 3, 'seed': seed, 'divergent': 0, 'examples': []})

    def test_bench_samples_real_work(self):
        # Two synthetic cycles reuse the same generation/addresses with
        # different readings; the address-exact fold marks those heads
        # conflicted instead of pooling the overlapping sweeps.
        result = bench(layout(), 2, 1)
        self.assertEqual(result['records'], 8)
        self.assertEqual(result['shipments'], 8)
        self.assertEqual(result['ready_heads'], 0)
        self.assertGreater(result['p95_ms'], 0)
        self.assertGreater(result['peak_bytes'], 0)

    def test_bench_single_cycle_is_ready(self):
        result = bench(layout(), 1, 1)
        self.assertEqual(result['records'], 4)
        self.assertEqual(result['ready_heads'], 2)
