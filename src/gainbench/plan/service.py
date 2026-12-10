import hashlib
from pathlib import Path

from ..image.service import load
from ..layout.service import token
from .contracts import Preparation

SCOPES = ('complete', 'active-patch')


def derive_prep_id(digest, window, base_revision, label):
    raw = f'{digest}|{window}|{base_revision}|{label}'.encode('utf-8')
    return 'prep-' + hashlib.sha256(raw).hexdigest()[:16]


class PlanService:
    """Create and replay preparation orders through the controller.

    Orders live in the controller's SQLite state so they survive process
    restarts. Activation and the consumed-marker update commit in one
    controller transaction, which makes a retried consumed order return its
    original receipt without a second device write even after a crash.
    """

    def __init__(self, controller):
        self.controller = controller
        self.layout = controller.layout

    def issue(self, *, label, payload, profile, prep_id=None, scope='complete'):
        token(label, 'label')
        if scope not in SCOPES:
            raise ValueError('scope must be complete or active-patch')
        state = self.controller.state()
        if prep_id is None:
            prep_id = derive_prep_id(profile.digest, state.window, state.revision, label)
        token(prep_id, 'preparation id')
        row, created = self.controller.store_preparation(
            prep_id=prep_id,
            label=label,
            window=state.window,
            base_revision=state.revision,
            serial=profile.serial,
            layout_id=profile.layout_id,
            digest=profile.digest,
            image=payload,
            gains=profile.gains,
            scope=scope,
        )
        return Preparation.from_row(row, created=created)

    def get(self, prep_id):
        token(prep_id, 'preparation id')
        row = self.controller.preparation_row(prep_id)
        if row is None:
            raise ValueError(f'unknown preparation {prep_id}')
        return Preparation.from_row(row)

    def list(self):
        return [Preparation.from_row(row) for row in self.controller.preparation_rows()]

    def activate(self, prep_id, image_path=None):
        preparation = self.get(prep_id)
        if image_path is not None:
            _data, profile = load(Path(image_path), self.layout)
            if profile.digest != preparation.digest:
                raise ValueError(
                    f'preparation {prep_id} content mismatch: {image_path} digest '
                    f'{profile.digest} does not match prepared digest {preparation.digest}'
                )
        outcome = self.controller.activate_preparation(prep_id)
        return {
            'replayed': outcome['replayed'],
            'receipt': outcome['receipt'],
            'preparation': Preparation.from_row(outcome['prep']),
            'device': outcome['device'].describe(),
        }
