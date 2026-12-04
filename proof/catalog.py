from dataclasses import dataclass

from rounds.store import BusinessError, identifier


@dataclass(frozen=True)
class CandidateCatalog:
    sources: tuple[str, ...]
    correct_source: str

    def ordered_subset(self, members) -> tuple[str, ...]:
        selected = set(members)
        return tuple(source for source in self.sources if source in selected)


def build_catalog(candidates, correct_source) -> CandidateCatalog:
    if not isinstance(candidates, list) or not candidates:
        raise BusinessError('invalid_candidates')
    sources = tuple(identifier(item, 'invalid_candidate') for item in candidates)
    if len(set(sources)) != len(sources):
        raise BusinessError('duplicate_candidate')
    correct_source = identifier(correct_source, 'invalid_correct_source')
    if correct_source not in sources:
        raise BusinessError('unknown_correct_source')
    return CandidateCatalog(sources, correct_source)
