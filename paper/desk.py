import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from issue.grants import GrantPermit
from rounds.store import BusinessError, identifier


@dataclass(frozen=True)
class DeskAttempt:
    permit: GrantPermit
    paper_no: int | None


class DeskLedger:
    def __init__(self, path, desk):
        self.path = Path(path)
        self.desk = identifier(desk, 'invalid_desk')

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            yield conn

    @contextmanager
    def write_transaction(self):
        with self._connection() as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            yield conn

    def initialize(self):
        with self.write_transaction() as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS desk_identity (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1), desk TEXT NOT NULL
                )
            ''')
            conn.execute('INSERT OR IGNORE INTO desk_identity VALUES (1, ?)', (self.desk,))
            stored = conn.execute('SELECT desk FROM desk_identity').fetchone()
            if stored['desk'] != self.desk:
                raise BusinessError('ledger_desk_conflict', 409)
            conn.execute('''
                CREATE TABLE IF NOT EXISTS printed_papers (
                    paper_no INTEGER PRIMARY KEY,
                    attempt TEXT NOT NULL UNIQUE,
                    round_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    permit TEXT NOT NULL,
                    UNIQUE (round_id, request_id),
                    CHECK (paper_no > 0)
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS voided_attempts (
                    attempt TEXT PRIMARY KEY,
                    round_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    permit TEXT NOT NULL,
                    UNIQUE (round_id, request_id)
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS seat_adjudications (
                    round_id TEXT NOT NULL,
                    move_id TEXT NOT NULL,
                    visitor_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('rejected', 'departed')),
                    departure TEXT,
                    response TEXT NOT NULL,
                    PRIMARY KEY (round_id, move_id),
                    CHECK ((status = 'departed') = (departure IS NOT NULL))
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS seat_admissions (
                    round_id TEXT NOT NULL,
                    move_id TEXT NOT NULL,
                    departure TEXT NOT NULL,
                    response TEXT NOT NULL,
                    PRIMARY KEY (round_id, move_id)
                )
            ''')

    @staticmethod
    def _decode(row) -> DeskAttempt:
        return DeskAttempt(GrantPermit(**json.loads(row['permit'])), row['paper_no'])

    def read_attempt(self, conn, permit: GrantPermit) -> DeskAttempt | None:
        key = (permit.attempt, permit.round_id, permit.request_id)
        rows = conn.execute('''
            SELECT permit, paper_no FROM printed_papers
            WHERE attempt = ? OR (round_id = ? AND request_id = ?)
            UNION ALL
            SELECT permit, NULL AS paper_no FROM voided_attempts
            WHERE attempt = ? OR (round_id = ? AND request_id = ?)
        ''', (*key, *key)).fetchall()
        if not rows:
            return None
        if len(rows) != 1:
            raise BusinessError('desk_terminal_conflict', 409)
        record = self._decode(rows[0])
        if record.permit != permit:
            raise BusinessError('permit_conflict', 409)
        return record

    @staticmethod
    def _values(permit: GrantPermit):
        return permit.attempt, permit.round_id, permit.request_id, json.dumps(vars(permit))

    def record_print(self, conn, permit: GrantPermit) -> DeskAttempt:
        new = conn.execute('''
            INSERT INTO printed_papers (attempt, round_id, request_id, permit) VALUES (?, ?, ?, ?)
        ''', self._values(permit))
        return DeskAttempt(permit, new.lastrowid)

    def record_void(self, conn, permit: GrantPermit) -> DeskAttempt:
        conn.execute('''
            INSERT INTO voided_attempts (attempt, round_id, request_id, permit) VALUES (?, ?, ?, ?)
        ''', self._values(permit))
        return DeskAttempt(permit, None)

    def list_printed(self, round_id: str, conn=None) -> list[DeskAttempt]:
        if conn is not None:
            rows = conn.execute('''
                SELECT permit, paper_no FROM printed_papers WHERE round_id = ? ORDER BY paper_no
            ''', (round_id,))
            return [self._decode(row) for row in rows]
        with self._connection() as connection:
            rows = connection.execute('''
                SELECT permit, paper_no FROM printed_papers WHERE round_id = ? ORDER BY paper_no
            ''', (round_id,))
            return [self._decode(row) for row in rows]

    def query(self, permit: GrantPermit) -> DeskAttempt | None:
        with self._connection() as conn:
            return self.read_attempt(conn, permit)


def validate_desk_scope(ledger: DeskLedger, permit: GrantPermit) -> None:
    if ledger.desk != permit.desk:
        raise BusinessError('wrong_desk', 409)
