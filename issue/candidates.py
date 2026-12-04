from collections.abc import Iterable, Mapping

from issue.exposure import RoundExposure
from proof.catalog import CandidateCatalog
from proof.clues import ClueDefinition


def common_candidates(catalog: CandidateCatalog, supports: Iterable[Iterable[str]]) -> tuple[str, ...]:
    remaining = set(catalog.sources)
    for members in supports:
        remaining.intersection_update(members)
    return catalog.ordered_subset(remaining)


def select_clue(catalog: CandidateCatalog, clues: Mapping[str, ClueDefinition],
                exposure: RoundExposure, alternatives: tuple[str, ...]) -> tuple[str, ClueDefinition | None]:
    confirmed = set(common_candidates(catalog, (clues[name].supports for name in exposure.printed)))
    reserved = confirmed.copy()
    for name in exposure.possible:
        reserved.intersection_update(clues[name].supports)

    could_be_safe = False
    for name in alternatives:
        clue = clues[name]
        if len(reserved.intersection(clue.supports)) >= 2:
            return 'issued', clue
        if len(confirmed.intersection(clue.supports)) >= 2:
            could_be_safe = True
    return ('pending' if could_be_safe else 'rejected'), None
