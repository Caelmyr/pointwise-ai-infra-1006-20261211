import json
from contextlib import contextmanager

from .contracts import JournalEntry, Upload
from .database import Database, store
from ..frames.service import parse_records


class Vault:
    def __init__(self, filename, layout):
        self.db = Database(filename)
        self.layout = layout

    def close(self):
        self.db.close()

    def append(self, batch):
        inserted = repeated = stale = 0
        with self.db.transaction() as conn:
            for row in batch.rows:
                if row.generation != self.layout.generation:
                    stale += 1
                    continue
                payload = json.dumps(row.wire(), separators=(',', ':'))
                if store(conn, self.layout.serial, row, payload):
                    inserted += 1
                else:
                    repeated += 1
            upload = Upload(len(batch.rows), inserted, repeated, stale)
            conn.execute(
                'INSERT INTO ingestion_log (serial, generation, seen, inserted, repeated, stale) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                (*self.key, upload.seen, upload.inserted, upload.repeated, upload.stale),
            )
        return upload

    @property
    def key(self):
        return self.layout.serial, self.layout.generation

    def fragments(self, head=None):
        sql = 'SELECT payload FROM fragments WHERE serial=? AND generation=?'
        args = self.key
        if head is not None:
            self.layout.head(head)
            sql += ' AND head=?'
            args = (*args, head)
        cursor = self.db.connection.execute(sql + ' ORDER BY sequence', args)
        for row in cursor:
            yield parse_records([json.loads(row['payload'])], self.layout).rows[0]

    def journal(self, after=0, limit=100):
        if not 0 <= after or not 1 <= limit <= 1000:
            raise ValueError('invalid journal page')
        cursor = self.db.connection.execute(
            'SELECT sequence, head, part, shipment, live_slots, digest FROM fragments '
            'WHERE serial=? AND generation=? AND sequence>? ORDER BY sequence LIMIT ?',
            (*self.key, after, limit),
        )
        return [JournalEntry(*row).describe() for row in cursor]

    def uploads(self):
        cursor = self.db.connection.execute(
            'SELECT seen, inserted, repeated, stale FROM ingestion_log '
            'WHERE serial=? AND generation=? ORDER BY sequence DESC LIMIT 20', self.key,
        )
        return [Upload(*row).describe() for row in cursor]


@contextmanager
def open_vault(filename, layout):
    vault = Vault(filename, layout)
    try:
        yield vault
    finally:
        vault.close()
