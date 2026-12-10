import json
from datetime import datetime, timezone

from .contracts import DeviceState, FlashReceipt
from .registers import (
    advance,
    connect,
    get_preparation,
    insert_preparation,
    install,
    list_preparations,
    mark_preparation_consumed,
    register,
    write,
)
from ..image.service import build, verify
from ..layout.service import token


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Controller:
    def __init__(self, filename, layout):
        self.filename = filename
        self.layout = layout

    def provision(self, window):
        token(window, 'window')
        data, _ = build(self.layout, self.layout.factory_image())
        with connect(self.filename, write=True) as conn:
            if conn.execute('SELECT 1 FROM controller').fetchone() is None:
                install(conn, window, self.layout.serial, data)
            return self._read(register(conn))

    def _read(self, row):
        profile = verify(row['image'], self.layout)
        return DeviceState(row['serial'], row['window'], row['revision'], bool(row['spent']), profile.digest, profile.gains)

    def state(self):
        with connect(self.filename) as conn:
            return self._read(register(conn))

    def roll(self, window):
        token(window, 'window')
        with connect(self.filename, write=True) as conn:
            row = register(conn)
            self._read(row)
            if window != row['window']:
                advance(conn, row, window)
            return self._read(register(conn))

    def flash(self, payload, expected_revision, label):
        token(label, 'label')
        profile = verify(payload, self.layout)
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError('expected revision must be nonnegative')
        with connect(self.filename, write=True) as conn:
            row = register(conn)
            self._read(row)
            if row['revision'] != expected_revision:
                raise ValueError('controller revision changed')
            if row['spent']:
                raise ValueError('window write already used')
            revision = write(conn, row, profile.digest, payload, label)
            return FlashReceipt(revision, row['window'], profile.digest, label)

    def store_preparation(self, *, prep_id, label, window, base_revision, serial, layout_id,
                          digest, image, gains, scope, created_at=None):
        """Persist a preparation order.

        Re-issuing the same id with byte-identical content and the same
        window/baseline returns the stored row (idempotent prepare). Reusing an
        id for inconsistent content or a different baseline is rejected.
        """
        timestamp = created_at or utc_now()
        gains_json = json.dumps(gains, sort_keys=True, separators=(',', ':'))
        with connect(self.filename, write=True) as conn:
            existing = get_preparation(conn, prep_id)
            if existing is not None:
                if (existing['digest'] != digest or existing['window'] != window
                        or existing['base_revision'] != base_revision
                        or bytes(existing['image']) != bytes(image)):
                    raise ValueError(
                        f'preparation {prep_id} is already used for different content '
                        'or a different window/baseline'
                    )
                return existing, False
            insert_preparation(conn, {
                'prep_id': prep_id,
                'label': label,
                'window': window,
                'base_revision': base_revision,
                'serial': serial,
                'layout_id': layout_id,
                'digest': digest,
                'image': image,
                'gains': gains_json,
                'scope': scope,
                'created_at': timestamp,
                'updated_at': timestamp,
            })
            return get_preparation(conn, prep_id), True

    def preparation_row(self, prep_id):
        with connect(self.filename) as conn:
            return get_preparation(conn, prep_id)

    def preparation_rows(self):
        with connect(self.filename) as conn:
            return list_preparations(conn)

    def activate_preparation(self, prep_id):
        """Activate a preparation order with retry/idempotency semantics.

        A consumed order is replayed with its original receipt and never writes
        the device again. A prepared order must still match the preparation-time
        window AND baseline revision (a window roll that leaves the revision
        unchanged is still a stale order); the flash and the consumed marker are
        committed together so a restart mid-retry cannot double-write.
        """
        with connect(self.filename, write=True) as conn:
            row = register(conn)
            device = self._read(row)
            prep = get_preparation(conn, prep_id)
            if prep is None:
                raise ValueError(f'unknown preparation {prep_id}')
            if prep['status'] == 'consumed' and prep['receipt_revision'] is not None:
                receipt = FlashReceipt(
                    prep['receipt_revision'], prep['receipt_window'],
                    prep['digest'], prep['label'],
                )
                return {'replayed': True, 'receipt': receipt, 'prep': prep, 'device': device}
            if prep['window'] != row['window']:
                raise ValueError(
                    f"stale preparation {prep_id}: prepared for window {prep['window']!r}, "
                    f"active window is {row['window']!r}"
                )
            if prep['base_revision'] != row['revision']:
                raise ValueError(
                    f"stale preparation {prep_id}: prepared at baseline revision "
                    f"{prep['base_revision']}, active revision is {row['revision']}"
                )
            if row['spent']:
                raise ValueError('window write already used')
            profile = verify(bytes(prep['image']), self.layout)
            if profile.digest != prep['digest']:
                raise ValueError(f'preparation {prep_id} record digest does not match its image')
            revision = write(conn, row, profile.digest, bytes(prep['image']), prep['label'])
            receipt = FlashReceipt(revision, row['window'], profile.digest, prep['label'])
            mark_preparation_consumed(conn, prep_id, revision, row['window'], utc_now())
            updated = get_preparation(conn, prep_id)
            device = self._read(register(conn))
            return {'replayed': False, 'receipt': receipt, 'prep': updated, 'device': device}

    def history(self, limit=20):
        if not 1 <= limit <= 100:
            raise ValueError('invalid history limit')
        with connect(self.filename) as conn:
            self._read(register(conn))
            rows = conn.execute('SELECT * FROM writes ORDER BY revision DESC LIMIT ?', (limit,))
            return [FlashReceipt(*row).describe() for row in rows]


def window_ledger(controller):
    with connect(controller.filename) as conn:
        active = controller._read(register(conn))
        rows = conn.execute(
            'SELECT windows.window, entered_revision, writes.revision, writes.digest, writes.label '
            'FROM windows LEFT JOIN writes USING(window) ORDER BY windows.rowid'
        )
        windows = []
        for row in rows:
            change = None
            if row['revision'] is not None:
                change = FlashReceipt(row['revision'], row['window'], row['digest'], row['label']).describe()
            windows.append({
                'window': row['window'],
                'starting_revision': row['entered_revision'],
                'open': row['window'] == active.window,
                'write': change,
            })
    return {'windows': windows, 'current_revision': active.revision}
