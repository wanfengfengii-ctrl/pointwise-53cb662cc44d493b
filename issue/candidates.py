from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from issue.exposure import RoundExposure
from proof.catalog import CandidateCatalog
from proof.clues import ClueDefinition


# 统一的在途承诺口径（发证与隔席裁决共用）：
# 1. 已正式实印的纸按其支持项求交，是确定约束（confirmed）；
# 2. 已签发但尚未结清（未正式作废）的许可仍可能兑现，按最坏情形继续求交（reserved）；
# 3. 已正式作废的许可不再参与；
# 4. 无论发证还是换席放行，都要求 reserved 交集至少保留两个版源；
#    若仅 confirmed 满足而 reserved 不满足，则未知终局可能改变资格，按待核处理。
COMMITMENT_POLICY = {
    'version': 1,
    'safe_threshold': 2,
    'printed_are_confirmed': True,
    'issued_unsettled_count_as_possible': True,
    'formally_voided_excluded': True,
    'move_combination': ['departure_east_papers', 'west_actual_papers', 'west_redeemable_permits'],
}


def common_candidates(catalog: CandidateCatalog, supports: Iterable[Iterable[str]]) -> tuple[str, ...]:
    remaining = set(catalog.sources)
    for members in supports:
        remaining.intersection_update(members)
    return catalog.ordered_subset(remaining)


@dataclass(frozen=True)
class CommitmentView:
    confirmed: tuple[str, ...]
    reserved: tuple[str, ...]


def commitment_view(catalog: CandidateCatalog, printed_supports: Iterable[Iterable[str]],
                    possible_supports: Iterable[Iterable[str]]) -> CommitmentView:
    confirmed = set(common_candidates(catalog, printed_supports))
    reserved = set(confirmed)
    for members in possible_supports:
        reserved.intersection_update(members)
    return CommitmentView(catalog.ordered_subset(confirmed), catalog.ordered_subset(reserved))


def move_guaranteed_safe(catalog: CandidateCatalog, east_papers: Iterable[dict],
                         west_papers: Iterable[dict],
                         west_permit_supports: Iterable[Iterable[str]]) -> bool:
    """隔席放行的硬性口径：离席首执所载东纸 + 西台实纸 + 仍可兑现的西纸许可，
    合看在最坏兑现情形下仍须至少保留两个版源。"""
    printed = [paper['supports'] for paper in (*east_papers, *west_papers)]
    view = commitment_view(catalog, printed, west_permit_supports)
    return len(view.reserved) >= COMMITMENT_POLICY['safe_threshold']


def select_clue(catalog: CandidateCatalog, clues: Mapping[str, ClueDefinition],
                exposure: RoundExposure, alternatives: tuple[str, ...]) -> tuple[str, ClueDefinition | None]:
    view = commitment_view(
        catalog,
        (clues[name].supports for name in exposure.printed),
        (clues[name].supports for name in exposure.possible),
    )
    confirmed = set(view.confirmed)
    reserved = set(view.reserved)

    could_be_safe = False
    for name in alternatives:
        clue = clues[name]
        if len(reserved.intersection(clue.supports)) >= 2:
            return 'issued', clue
        if len(confirmed.intersection(clue.supports)) >= 2:
            could_be_safe = True
    return ('pending' if could_be_safe else 'rejected'), None
