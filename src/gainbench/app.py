from pathlib import Path

from .controller.service import Controller, window_ledger
from .diagnostics.service import bench, bench_series, delivery_matrix, gain_repeatability, replay
from .frames.service import open_batch, parse_records, record_preview, summarize, transport_coverage
from .image.service import (
    build,
    describe_write_impact,
    export,
    from_inspection,
    load,
    transport_header,
)
from .layout.service import compare_layouts, controller_bounds, from_file, manifest, overlay
from .plan.service import PlanService
from .reduction.service import (
    blocker_summary,
    compare_gains,
    frame_quality,
    inspect,
    require_full,
)
from .vault.service import open_vault


class Application:
    def __init__(self, layout_path, state):
        self.spec = from_file(layout_path)
        state = Path(state)
        self.vault = state / 'shipments.sqlite'
        self.controller = Controller(state / 'registers.sqlite', self.spec)
        self.plans = PlanService(self.controller)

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

    def activate(self, path=None, expected_revision=None, label=None, prep_id=None):
        if prep_id is not None:
            return self.activate_preparation(prep_id, path)
        if path is None or expected_revision is None or label is None:
            raise ValueError(
                'activate needs PATH with --expected-revision and --label, '
                'or --prep PREP_ID [IMAGE_PATH]'
            )
        data, _ = load(Path(path), self.spec)
        return self.controller.flash(data, expected_revision, label).describe()

    def activate_preparation(self, prep_id, image_path=None):
        outcome = self.plans.activate(prep_id, image_path)
        return {
            'mode': 'preparation',
            'replayed': outcome['replayed'],
            'prep_id': prep_id,
            'preparation': outcome['preparation'].describe(),
            'receipt': outcome['receipt'].describe(),
            'device': outcome['device'],
        }

    def prepare(self, label, prep_id=None, image=None, out=None, scope='complete'):
        if scope not in ('complete', 'active-patch'):
            raise ValueError('scope must be complete or active-patch')
        report = self._report()
        if report.conflict_heads():
            raise ValueError(
                'cannot prepare a download with conflicting evidence: '
                + ', '.join(report.conflict_heads())
            )
        image_path = Path(image) if image else None
        recorded_scope = scope
        if image_path is not None:
            # An externally assembled DPG1 always covers the whole layout.
            payload, profile = load(image_path, self.spec)
            recorded_scope = 'complete'
        else:
            device_state = self.controller.state()
            if scope == 'complete':
                gains = require_full(self.spec, report)
            else:
                patch = report.patch()
                if not patch:
                    raise ValueError('active-patch preparation needs at least one ready head')
                # Ready heads take their address-exact gains; every other head
                # keeps the gain the device currently has (its original gain).
                gains = overlay(self.spec, device_state.gains, patch)
            payload, profile = build(self.spec, gains)
        if out:
            export(Path(out), payload, self.spec)
        preparation = self.plans.issue(
            label=label,
            payload=payload,
            profile=profile,
            prep_id=prep_id,
            scope=recorded_scope,
        )
        result = {
            'created': preparation.created,
            'preparation': preparation.describe(),
            'image': profile.describe(),
        }
        if out:
            result['image_path'] = str(Path(out))
        return result

    def preparations(self):
        return {'preparations': [item.describe() for item in self.plans.list()]}

    def preparation(self, prep_id):
        return self.plans.get(prep_id).describe()

    def readiness(self):
        report = self._report()
        state = self.controller.state()
        blockers = blocker_summary(self.spec, report)
        conflict_heads = list(report.conflict_heads())

        complete_option = None
        if not blockers:
            gains = require_full(self.spec, report)
            payload, profile = build(self.spec, gains)
            complete_option = {
                'available': True,
                'digest': profile.digest,
                'gains': profile.gains,
                'checksum': f'{profile.checksum:08x}',
                'payload_bytes': len(payload),
            }

        early_option = None
        patch = report.patch()
        if not conflict_heads and patch:
            patched = overlay(self.spec, state.gains, patch)
            _payload, profile = build(self.spec, patched)
            early_option = {
                'available': True,
                'scope': 'active-patch',
                'ready_heads': sorted(patch),
                'digest': profile.digest,
                'gains': profile.gains,
                'checksum': f'{profile.checksum:08x}',
            }

        if conflict_heads:
            delivery_state = 'conflict'
        elif blockers:
            delivery_state = 'incomplete'
        elif complete_option['digest'] == state.image_digest:
            delivery_state = 'delivered'
        else:
            delivery_state = 'ready-not-delivered'

        return {
            'strategy': 'reserve-dual-write',
            'generation': report.generation,
            'window': state.window,
            'revision': state.revision,
            'spent': state.spent,
            'write_opportunity': not state.spent,
            'serial': state.serial,
            'device_digest': state.image_digest,
            'device_gains': state.gains,
            'report': report.describe(),
            'ready': not blockers,
            'conflict_heads': conflict_heads,
            'blockers': blockers,
            'options': {
                'reserve_complete': complete_option or {'available': False},
                'early_ready_heads': early_option or {'available': False},
            },
            'delivery': {
                'state': delivery_state,
                'device_matches_candidate': (
                    complete_option is not None
                    and complete_option['digest'] == state.image_digest
                ),
                'differing_heads': compare_gains(report, state.gains),
            },
        }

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
