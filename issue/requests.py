import json
from dataclasses import dataclass

from rounds.store import BusinessError


@dataclass(frozen=True)
class ClueRequest:
    round_id: str
    request_id: str
    desk: str
    alternatives: tuple[str, ...]
    status: str
    permit: dict | None = None
    outcome: dict | None = None

    @property
    def attempt(self) -> str | None:
        return self.permit['attempt'] if self.permit else None

    def result(self) -> dict:
        if self.outcome is not None:
            return self.outcome
        if self.status == 'issued':
            return {'status': 'issued', 'permit': self.permit}
        if self.status == 'rejected':
            return {'status': 'rejected', 'reason': 'no_safe_clue'}
        return {'status': 'pending', 'reason': 'candidates_unsettled'}


def match_request(stored: ClueRequest, desk: str, alternatives: tuple[str, ...]) -> None:
    if (stored.desk, stored.alternatives) != (desk, alternatives):
        raise BusinessError('request_conflict', 409)


class RequestRepository:
    def __init__(self, conn):
        self.conn = conn

    def initialize(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS clue_requests (
                round_id TEXT NOT NULL REFERENCES sessions(round_id),
                request_id TEXT NOT NULL,
                desk TEXT NOT NULL,
                alternatives TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','rejected','issued','printed','voided')),
                attempt TEXT UNIQUE,
                permit TEXT,
                outcome TEXT,
                PRIMARY KEY (round_id, request_id),
                CHECK ((attempt IS NULL) = (permit IS NULL)),
                CHECK ((status IN ('pending','rejected')) = (attempt IS NULL)),
                CHECK ((status IN ('printed','voided')) = (outcome IS NOT NULL))
            )
        ''')

    @staticmethod
    def _read(row) -> ClueRequest | None:
        if row is None:
            return None
        return ClueRequest(row['round_id'], row['request_id'], row['desk'], tuple(json.loads(row['alternatives'])),
                           row['status'], json.loads(row['permit']) if row['permit'] else None,
                           json.loads(row['outcome']) if row['outcome'] else None)

    def find(self, round_id: str, request_id: str) -> ClueRequest | None:
        row = self.conn.execute('SELECT * FROM clue_requests WHERE round_id = ? AND request_id = ?',
                                (round_id, request_id)).fetchone()
        return self._read(row)

    def remember(self, request: ClueRequest) -> None:
        self.conn.execute('''
            INSERT INTO clue_requests (round_id, request_id, desk, alternatives, status, attempt, permit)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (round_id, request_id) DO UPDATE
            SET status = excluded.status, attempt = excluded.attempt, permit = excluded.permit
        ''', (request.round_id, request.request_id, request.desk, json.dumps(request.alternatives),
              request.status, request.attempt, json.dumps(request.permit) if request.permit else None))

    def find_attempt(self, attempt: str) -> ClueRequest | None:
        row = self.conn.execute('SELECT * FROM clue_requests WHERE attempt = ?', (attempt,)).fetchone()
        return self._read(row)

    def list_round_attempts(self, round_id: str) -> list[ClueRequest]:
        rows = self.conn.execute('''
            SELECT * FROM clue_requests WHERE round_id = ? AND attempt IS NOT NULL ORDER BY rowid
        ''', (round_id,))
        return [self._read(row) for row in rows]

    def save_outcome(self, attempt: str, outcome: dict) -> None:
        changed = self.conn.execute('''
            UPDATE clue_requests SET status = ?, outcome = ? WHERE attempt = ? AND status = 'issued'
        ''', (outcome['status'], json.dumps(outcome), attempt))
        if changed.rowcount != 1:
            raise BusinessError('attempt_already_settled', 409)
