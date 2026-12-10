from contextlib import contextmanager
from pathlib import Path
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS controller (
    slot INTEGER PRIMARY KEY CHECK(slot = 1),
    serial TEXT NOT NULL,
    window TEXT NOT NULL,
    revision INTEGER NOT NULL,
    spent INTEGER NOT NULL,
    image BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS windows (
    window TEXT PRIMARY KEY,
    entered_revision INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS writes (
    revision INTEGER PRIMARY KEY,
    window TEXT UNIQUE NOT NULL,
    digest TEXT NOT NULL,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preparations (
    prep_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    window TEXT NOT NULL,
    base_revision INTEGER NOT NULL,
    serial TEXT NOT NULL,
    layout_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    image BLOB NOT NULL,
    gains TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'complete',
    status TEXT NOT NULL,
    receipt_revision INTEGER,
    receipt_window TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@contextmanager
def connect(filename, write=False):
    Path(filename).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(filename, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.executescript(SCHEMA)
        connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield connection
            connection.execute('COMMIT')
        except BaseException:
            connection.execute('ROLLBACK')
            raise
    finally:
        connection.close()


def register(conn):
    row = conn.execute('SELECT * FROM controller WHERE slot=1').fetchone()
    if row is None:
        raise ValueError('controller needs provisioning')
    return row


def install(conn, window, serial, data):
    conn.execute('INSERT INTO controller VALUES (1, ?, ?, 0, 0, ?)', (serial, window, data))
    conn.execute('INSERT INTO windows VALUES (?, 0)', (window,))


def advance(conn, row, window):
    if conn.execute('SELECT 1 FROM windows WHERE window=?', (window,)).fetchone():
        raise ValueError('window has already been opened')
    conn.execute('INSERT INTO windows VALUES (?, ?)', (window, row['revision']))
    conn.execute('UPDATE controller SET window=?, spent=0 WHERE slot=1', (window,))


def write(conn, row, digest, payload, label):
    revision = row['revision'] + 1
    conn.execute('UPDATE controller SET revision=?, spent=1, image=? WHERE slot=1', (revision, payload))
    conn.execute('INSERT INTO writes VALUES (?, ?, ?, ?)', (revision, row['window'], digest, label))
    return revision


def get_preparation(conn, prep_id):
    return conn.execute('SELECT * FROM preparations WHERE prep_id=?', (prep_id,)).fetchone()


def list_preparations(conn):
    return conn.execute('SELECT * FROM preparations ORDER BY rowid').fetchall()


def insert_preparation(conn, row):
    conn.execute(
        'INSERT INTO preparations (prep_id, label, window, base_revision, serial, layout_id, '
        'digest, image, gains, scope, status, receipt_revision, receipt_window, created_at, updated_at) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)',
        (
            row['prep_id'], row['label'], row['window'], row['base_revision'],
            row['serial'], row['layout_id'], row['digest'], row['image'], row['gains'],
            row['scope'], 'prepared', row['created_at'], row['updated_at'],
        ),
    )


def mark_preparation_consumed(conn, prep_id, revision, window, updated_at):
    conn.execute(
        'UPDATE preparations SET status=?, receipt_revision=?, receipt_window=?, updated_at=? '
        'WHERE prep_id=?',
        ('consumed', revision, window, updated_at, prep_id),
    )