import json
from dataclasses import asdict, dataclass

from proof.catalog import CandidateCatalog
from proof.clues import ClueDefinition
from proof.preview import CluePreview
from rounds.store import BusinessError


@dataclass(frozen=True)
class FrozenEdition:
    edition_id: int
    catalog: CandidateCatalog
    clues: tuple[ClueDefinition, ...]
    previews: tuple[CluePreview, ...]

    def by_clue(self) -> dict[str, ClueDefinition]:
        return {clue.clue_id: clue for clue in self.clues}

    def published(self) -> dict:
        return {
            'status': 'frozen',
            'edition_id': self.edition_id,
            'previews': [preview.as_json() for preview in self.previews],
        }


class EditionRepository:
    def __init__(self, conn):
        self.conn = conn

    def initialize(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS editions (
                edition_id INTEGER PRIMARY KEY,
                catalog TEXT NOT NULL,
                clues TEXT NOT NULL,
                previews TEXT NOT NULL,
                seed TEXT UNIQUE
            )
        ''')

    def insert(self, catalog, clues, previews, *, seed=None) -> FrozenEdition:
        cursor = self.conn.execute('''
            INSERT INTO editions (catalog, clues, previews, seed) VALUES (?, ?, ?, ?)
        ''', (json.dumps(asdict(catalog)), json.dumps([asdict(clue) for clue in clues]),
              json.dumps([preview.as_json() for preview in previews]), seed))
        return FrozenEdition(cursor.lastrowid, catalog, clues, previews)

    def read(self, edition_id: int) -> FrozenEdition:
        row = self.conn.execute('SELECT * FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
        if row is None:
            raise BusinessError('edition_not_found', 404)
        catalog = json.loads(row['catalog'])
        clues = tuple(ClueDefinition(item['clue_id'], item['text'], tuple(item['supports']))
                      for item in json.loads(row['clues']))
        previews = tuple(CluePreview(item['clue_id'], item['text'], tuple(item['candidates']))
                         for item in json.loads(row['previews']))
        return FrozenEdition(edition_id, CandidateCatalog(tuple(catalog['sources']), catalog['correct_source']),
                             clues, previews)

    def seed_number(self, seed: str) -> int | None:
        row = self.conn.execute('SELECT edition_id FROM editions WHERE seed = ?', (seed,)).fetchone()
        return None if row is None else row['edition_id']
