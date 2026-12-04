import json
from dataclasses import dataclass


@dataclass(frozen=True)
class SeatMove:
    round_id: str
    move_id: str
    visitor_id: str
    status: str
    departure: dict | None = None
    reason: str | None = None

    @property
    def departure_json(self) -> str | None:
        return json.dumps(self.departure, sort_keys=True, separators=(',', ':'), allow_nan=False) \
            if self.departure is not None else None


class SeatMoveRepository:
    """讲评台登记的换席申请状态机：pending -> rejected | departed。"""

    def __init__(self, conn):
        self.conn = conn

    def initialize(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS seat_moves (
                round_id TEXT NOT NULL REFERENCES sessions(round_id),
                move_id TEXT NOT NULL,
                visitor_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','rejected','departed')),
                departure TEXT,
                reason TEXT,
                PRIMARY KEY (round_id, move_id),
                CHECK ((status = 'departed') = (departure IS NOT NULL))
            )
        ''')

    @staticmethod
    def _read(row) -> SeatMove | None:
        if row is None:
            return None
        departure = json.loads(row['departure']) if row['departure'] is not None else None
        return SeatMove(row['round_id'], row['move_id'], row['visitor_id'], row['status'],
                        departure, row['reason'])

    def find(self, round_id: str, move_id: str) -> SeatMove | None:
        row = self.conn.execute('SELECT * FROM seat_moves WHERE round_id = ? AND move_id = ?',
                                (round_id, move_id)).fetchone()
        return self._read(row)

    def find_pending(self, round_id: str) -> SeatMove | None:
        row = self.conn.execute(
            "SELECT * FROM seat_moves WHERE round_id = ? AND status = 'pending' ORDER BY rowid LIMIT 1",
            (round_id,)).fetchone()
        return self._read(row)

    def find_departed(self, round_id: str) -> SeatMove | None:
        row = self.conn.execute(
            "SELECT * FROM seat_moves WHERE round_id = ? AND status = 'departed' ORDER BY rowid LIMIT 1",
            (round_id,)).fetchone()
        return self._read(row)

    def insert_pending(self, round_id: str, move_id: str, visitor_id: str) -> None:
        self.conn.execute('''
            INSERT INTO seat_moves (round_id, move_id, visitor_id, status)
            VALUES (?, ?, ?, 'pending')
        ''', (round_id, move_id, visitor_id))

    def mark_rejected(self, round_id: str, move_id: str, reason: str | None = None) -> None:
        self.conn.execute('''
            UPDATE seat_moves SET status = 'rejected', reason = ?
            WHERE round_id = ? AND move_id = ? AND status = 'pending'
        ''', (reason, round_id, move_id))

    def mark_departed(self, round_id: str, move_id: str, departure: dict) -> None:
        encoded = json.dumps(departure, sort_keys=True, separators=(',', ':'), allow_nan=False)
        changed = self.conn.execute('''
            UPDATE seat_moves SET status = 'departed', departure = ?, reason = NULL
            WHERE round_id = ? AND move_id = ? AND status = 'pending'
        ''', (encoded, round_id, move_id))
        if changed.rowcount == 1:
            return
        existing = self.find(round_id, move_id)
        if existing is not None and existing.status == 'departed':
            return
        raise RuntimeError('seat_move_not_pending')
