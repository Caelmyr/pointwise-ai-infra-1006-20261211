import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS fragments (
    sequence INTEGER PRIMARY KEY,
    serial TEXT NOT NULL,
    generation TEXT NOT NULL,
    head TEXT NOT NULL,
    part INTEGER NOT NULL,
    shipment TEXT NOT NULL,
    digest TEXT NOT NULL,
    live_slots INTEGER NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE(serial, generation, shipment)
);
CREATE INDEX IF NOT EXISTS fragments_read ON fragments (serial, generation, head, sequence);
CREATE TABLE IF NOT EXISTS ingestion_log (
    sequence INTEGER PRIMARY KEY,
    serial TEXT NOT NULL,
    generation TEXT NOT NULL,
    seen INTEGER NOT NULL,
    inserted INTEGER NOT NULL,
    repeated INTEGER NOT NULL,
    stale INTEGER NOT NULL
);
"""


class Database:
    def __init__(self, filename):
        if filename != ':memory:':
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(filename, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA journal_mode=WAL')
        self.connection.executescript(SCHEMA)

    @contextmanager
    def transaction(self):
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            yield self.connection
            self.connection.execute('COMMIT')
        except BaseException:
            self.connection.execute('ROLLBACK')
            raise

    def close(self):
        self.connection.close()


def store(conn, serial, row, payload):
    cursor = conn.execute(
        'INSERT OR IGNORE INTO fragments (serial, generation, head, part, shipment, digest, live_slots, payload) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (serial, row.generation, row.head, row.part, row.shipment, row.digest, row.live_count, payload),
    )
    if cursor.rowcount:
        return True
    prior = conn.execute(
        'SELECT digest FROM fragments WHERE serial=? AND generation=? AND shipment=?',
        (serial, row.generation, row.shipment),
    ).fetchone()
    if prior['digest'] != row.digest:
        raise ValueError(f'conflicting reuse of shipment {row.shipment}')
    return False