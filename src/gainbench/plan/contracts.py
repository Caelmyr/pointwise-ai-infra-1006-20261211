import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Preparation:
    """A pinned calibration image bound to a window and a baseline revision."""

    prep_id: str
    label: str
    window: str
    base_revision: int
    serial: str
    layout_id: str
    digest: str
    gains: dict[str, int]
    scope: str
    status: str
    receipt_revision: int | None
    receipt_window: str | None
    created_at: str
    updated_at: str
    created: bool = False

    @classmethod
    def from_row(cls, row, created=False):
        return cls(
            prep_id=row['prep_id'],
            label=row['label'],
            window=row['window'],
            base_revision=row['base_revision'],
            serial=row['serial'],
            layout_id=row['layout_id'],
            digest=row['digest'],
            gains=json.loads(row['gains']),
            scope=row['scope'],
            status=row['status'],
            receipt_revision=row['receipt_revision'],
            receipt_window=row['receipt_window'],
            created_at=row['created_at'],
            updated_at=row['updated_at'],
            created=created,
        )

    def describe(self):
        return {
            'prep_id': self.prep_id,
            'label': self.label,
            'window': self.window,
            'base_revision': self.base_revision,
            'serial': self.serial,
            'layout_id': self.layout_id,
            'digest': self.digest,
            'gains': self.gains.copy(),
            'scope': self.scope,
            'status': self.status,
            'receipt_revision': self.receipt_revision,
            'receipt_window': self.receipt_window,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
            'created': self.created,
        }
