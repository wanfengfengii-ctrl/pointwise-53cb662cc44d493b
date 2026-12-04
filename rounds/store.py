import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class BusinessError(ValueError):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


def identifier(value, error: str) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 128
            or value != value.strip() or not value.isprintable()):
        raise BusinessError(error)
    return value


def positive_integer(value, error: str) -> int:
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise BusinessError(error)
    return value


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def transaction(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys = ON')
            with conn:
                conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield conn

    def initialize(self):
        from closeout.archive import CloseoutArchive
        from issue.requests import RequestRepository
        from proof.repository import EditionRepository
        from rounds.seat_moves import SeatMoveRepository
        from rounds.session import SessionRepository

        with self.transaction(write=True) as conn:
            EditionRepository(conn).initialize()
            SessionRepository(conn).initialize()
            RequestRepository(conn).initialize()
            SeatMoveRepository(conn).initialize()
            CloseoutArchive(conn).initialize()
