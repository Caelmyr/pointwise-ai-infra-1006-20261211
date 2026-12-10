from .contracts import DeviceState, FlashReceipt
from .registers import advance, connect, install, register, write
from ..image.service import build, verify
from ..layout.service import token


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
