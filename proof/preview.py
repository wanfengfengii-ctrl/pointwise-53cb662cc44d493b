from dataclasses import dataclass

from proof.catalog import CandidateCatalog
from proof.clues import ClueDefinition


@dataclass(frozen=True)
class CluePreview:
    clue_id: str
    text: str
    candidates: tuple[str, ...]

    def as_json(self) -> dict:
        return {
            'clue_id': self.clue_id,
            'text': self.text,
            'candidates': list(self.candidates),
        }


def build_previews(catalog: CandidateCatalog, clues: tuple[ClueDefinition, ...]):
    return tuple(CluePreview(clue.clue_id, clue.text, catalog.ordered_subset(clue.supports))
                 for clue in clues)
