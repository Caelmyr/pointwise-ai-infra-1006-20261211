from pathlib import Path

from .controller.service import Controller, window_ledger
from .diagnostics.service import bench, bench_series, delivery_matrix, gain_repeatability, replay
from .frames.service import open_batch, parse_records, record_preview, summarize, transport_coverage
from .image.service import describe_write_impact, export, from_inspection, load, transport_header
from .layout.service import compare_layouts, controller_bounds, from_file, manifest
from .reduction.service import compare_gains, frame_quality, inspect
from .vault.service import open_vault


class Application:
    def __init__(self, layout_path, state):
        self.spec = from_file(layout_path)
        state = Path(state)
        self.vault = state / 'shipments.sqlite'
        self.controller = Controller(state / 'registers.sqlite', self.spec)

    def layout(self):
        return manifest(self.spec)

    def _store(self, batch):
        with open_vault(self.vault, self.spec) as vault:
            details = vault.append(batch).describe()
        return {**summarize(batch, self.spec.generation), **details}

    def load(self, path):
        return self._store(open_batch(path, self.spec))

    def receive(self, records):
        return self._store(parse_records(records, self.spec))

    def _report(self):
        with open_vault(self.vault, self.spec) as vault:
            return inspect(self.spec, vault.fragments())

    def inspect(self):
        return self._report().describe()

    def journal(self, after=0, limit=100):
        with open_vault(self.vault, self.spec) as vault:
            return {'fragments': vault.journal(after, limit)}

    def image(self, path):
        data, profile = load(path, self.spec)
        return {**profile.describe(), 'transport': transport_header(data, self.spec)}

    def assemble(self, path):
        data, profile = from_inspection(self.spec, self._report())
        export(path, data, self.spec)
        return profile.describe()

    def activate(self, path, expected_revision, label):
        data, _ = load(path, self.spec)
        return self.controller.flash(data, expected_revision, label).describe()

    def provision(self, window):
        return self.controller.provision(window).describe()

    def device(self):
        return self.controller.state().describe()

    def roll(self, window):
        return self.controller.roll(window).describe()

    def history(self):
        return {'writes': self.controller.history()}

    def bench(self, cycles, repeats):
        return bench(self.spec, cycles, repeats)

    def fuzz(self, trials, seed):
        return replay(self.spec, trials, seed)

    def coverage(self):
        with open_vault(self.vault, self.spec) as vault:
            return transport_coverage(self.spec, vault.fragments())

    def windows(self):
        return window_ledger(self.controller)

    def review(self, path, warning_delta):
        payload, _ = load(path, self.spec)
        state = self.controller.state()
        impact = describe_write_impact(self.spec, payload, state.gains, warning_delta)
        return {**impact, 'based_on': state.revision, 'window': state.window}

    def qualify(self):
        report = self._report()
        state = self.controller.state()
        return {
            'quality': frame_quality(report),
            'changes': compare_gains(report, state.gains),
            'window': state.window,
        }

    def layout_change(self, path):
        other = from_file(path)
        return {
            'changes': compare_layouts(self.spec, other),
            'current': controller_bounds(self.spec),
            'incoming': controller_bounds(other),
        }

    def dropped(self, head):
        return delivery_matrix(self.spec, head)

    def repeatability(self, seed, replicates):
        return gain_repeatability(self.spec, seed, replicates)

    def preview(self, path, limit):
        batch = open_batch(path, self.spec)
        return {
            **summarize(batch, self.spec.generation),
            **record_preview(batch, self.spec.generation, limit),
            'layout': manifest(self.spec)['layout_id'],
        }

    def timings(self, cycles, points, repeats):
        return bench_series(self.spec, cycles, points, repeats)
