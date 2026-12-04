from proof.catalog import build_catalog
from proof.clues import validate_clues
from proof.preview import build_previews
from proof.repository import EditionRepository


def publish_edition(repository: EditionRepository, candidates, correct_source, clues, *, seed=None):
    catalog = build_catalog(candidates, correct_source)
    definitions = validate_clues(catalog, clues)
    previews = build_previews(catalog, definitions)
    return repository.insert(catalog, definitions, previews, seed=seed)
