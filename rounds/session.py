from dataclasses import dataclass

from rounds.roster import DeskRoster
from rounds.store import BusinessError


@dataclass(frozen=True)
class RoundSession:
    round_id: str
    edition_id: int
    roster: DeskRoster
    phase: str
    reveal_id: str | None = None
    separated: bool = False

    def as_json(self) -> dict:
        return {
            'round_id': self.round_id,
            'edition_id': self.edition_id,
            'desks': list(self.roster.names),
            'phase': self.phase,
            'separated': self.separated,
        }


class SessionRepository:
    def __init__(self, conn):
        self.conn = conn

    def initialize(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                round_id TEXT PRIMARY KEY,
                edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
                first_desk TEXT NOT NULL,
                second_desk TEXT NOT NULL,
                phase TEXT NOT NULL CHECK (phase IN ('blind', 'revealed', 'closed')),
                reveal_id TEXT UNIQUE,
                separated INTEGER NOT NULL DEFAULT 0 CHECK (separated IN (0, 1)),
                CHECK (first_desk <> second_desk),
                CHECK ((phase = 'blind') = (reveal_id IS NULL))
            )
        ''')
        columns = {row['name'] for row in self.conn.execute('PRAGMA table_info(sessions)')}
        if 'separated' not in columns:
            self.conn.execute('ALTER TABLE sessions ADD COLUMN separated INTEGER NOT NULL DEFAULT 0')

    def find(self, round_id: str) -> RoundSession | None:
        row = self.conn.execute('SELECT * FROM sessions WHERE round_id = ?', (round_id,)).fetchone()
        if row is None:
            return None
        return RoundSession(row['round_id'], row['edition_id'], DeskRoster(row['first_desk'], row['second_desk']),
                            row['phase'], row['reveal_id'], bool(row['separated']))

    def require(self, round_id: str) -> RoundSession:
        session = self.find(round_id)
        if session is None:
            raise BusinessError('round_not_found', 404)
        return session

    def insert(self, round_id: str, edition_id: int, roster: DeskRoster,
               separated: bool = False) -> RoundSession:
        self.conn.execute('''
            INSERT INTO sessions (round_id, edition_id, first_desk, second_desk, phase, separated)
            VALUES (?, ?, ?, ?, 'blind', ?)
        ''', (round_id, edition_id, *roster.names, 1 if separated else 0))
        return RoundSession(round_id, edition_id, roster, 'blind', None, separated)

    def mark_revealed(self, round_id: str, reveal_id: str) -> RoundSession:
        owner = self.conn.execute('SELECT round_id FROM sessions WHERE reveal_id = ?', (reveal_id,)).fetchone()
        if owner is not None:
            raise BusinessError('reveal_conflict', 409)
        changed = self.conn.execute('''
            UPDATE sessions SET phase = 'revealed', reveal_id = ? WHERE round_id = ? AND phase = 'blind'
        ''', (reveal_id, round_id))
        if changed.rowcount != 1:
            raise BusinessError('round_not_blind', 409)
        return self.require(round_id)

    def mark_closed(self, round_id: str) -> None:
        changed = self.conn.execute("UPDATE sessions SET phase = 'closed' WHERE round_id = ? AND phase = 'revealed'",
                                    (round_id,))
        if changed.rowcount != 1:
            raise BusinessError('round_not_revealed', 409)
