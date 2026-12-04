import json
from dataclasses import dataclass

from rounds.store import BusinessError


@dataclass(frozen=True)
class ArchivedReport:
    close_id: str
    round_id: str
    snapshot: dict | None
    collected: bool


class CloseoutArchive:
    def __init__(self, conn):
        self.conn = conn

    def initialize(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS closeouts (
                close_id TEXT PRIMARY KEY,
                round_id TEXT NOT NULL UNIQUE REFERENCES sessions(round_id),
                snapshot TEXT,
                collected INTEGER NOT NULL DEFAULT 0 CHECK (collected IN (0, 1)),
                CHECK (snapshot IS NOT NULL OR collected = 0)
            )
        ''')

    def bind_number(self, close_id: str, round_id: str) -> ArchivedReport:
        existing = self.find(close_id)
        if existing is not None:
            if existing.round_id != round_id:
                raise BusinessError('close_number_conflict', 409)
            return existing
        owner = self.conn.execute('SELECT close_id FROM closeouts WHERE round_id = ?', (round_id,)).fetchone()
        if owner is not None:
            raise BusinessError('round_close_number_conflict', 409)
        self.conn.execute('INSERT INTO closeouts (close_id, round_id) VALUES (?, ?)', (close_id, round_id))
        return ArchivedReport(close_id, round_id, None, False)

    def save(self, close_id: str, snapshot: dict) -> None:
        changed = self.conn.execute('UPDATE closeouts SET snapshot = ? WHERE close_id = ? AND snapshot IS NULL',
                                    (json.dumps(snapshot), close_id))
        if changed.rowcount != 1:
            raise BusinessError('archive_conflict', 409)

    def find(self, close_id: str) -> ArchivedReport | None:
        row = self.conn.execute('SELECT * FROM closeouts WHERE close_id = ?', (close_id,)).fetchone()
        if row is None:
            return None
        snapshot = json.loads(row['snapshot']) if row['snapshot'] is not None else None
        return ArchivedReport(row['close_id'], row['round_id'], snapshot, bool(row['collected']))

    def record_read(self, close_id: str) -> None:
        self.conn.execute('UPDATE closeouts SET collected = 1 WHERE close_id = ? AND snapshot IS NOT NULL',
                          (close_id,))
