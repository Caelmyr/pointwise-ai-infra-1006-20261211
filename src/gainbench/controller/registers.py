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