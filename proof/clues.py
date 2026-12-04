from dataclasses import dataclass

from proof.catalog import CandidateCatalog
from rounds.store import BusinessError, identifier


@dataclass(frozen=True)
class ClueDefinition:
    clue_id: str
    text: str
    supports: tuple[str, ...]


def validate_clues(catalog: CandidateCatalog, values) -> tuple[ClueDefinition, ...]:
    if not isinstance(values, list):
        raise BusinessError('invalid_clues')
    known = set(catalog.sources)
    definitions = {}
    for value in values:
        if (not isinstance(value, dict) or not {'id', 'supports'} <= value.keys()
                or value.keys() - {'id', 'text', 'supports'}):
            raise BusinessError('invalid_clue')
        clue_id = identifier(value['id'], 'invalid_clue_id')
        if clue_id in definitions:
            raise BusinessError('duplicate_clue')
        text = value.get('text', clue_id)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise BusinessError('invalid_clue_text')
        raw_support = value['supports']
        if not isinstance(raw_support, list):
            raise BusinessError('invalid_supports')
        members = {identifier(item, 'invalid_support') for item in raw_support}
        if members - known:
            raise BusinessError('unknown_support')
        if catalog.correct_source not in members:
            raise BusinessError('correct_source_excluded')
        definitions[clue_id] = ClueDefinition(clue_id, text, catalog.ordered_subset(members))
    return tuple(definitions.values())
