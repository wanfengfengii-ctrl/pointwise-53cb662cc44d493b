from dataclasses import dataclass

from issue.candidates import common_candidates
from issue.requests import ClueRequest
from proof.repository import FrozenEdition
from rounds.session import RoundSession


@dataclass(frozen=True)
class RoundAudit:
    waiting: tuple[str, ...]
    desks: list[dict]
    common_candidates: tuple[str, ...]


def order_papers(session: RoundSession, paper_views: dict[str, list[dict]]) -> list[dict]:
    return [{'desk': desk, 'papers': sorted(paper_views[desk], key=lambda paper: paper['paper_no'])}
            for desk in session.roster.names]


def paper_candidates(edition: FrozenEdition, desks: list[dict]) -> tuple[str, ...]:
    return common_candidates(edition.catalog, (paper['supports'] for desk in desks for paper in desk['papers']))


def audit_round(session: RoundSession, edition: FrozenEdition, attempts: list[ClueRequest],
                paper_views: dict[str, list[dict]]) -> RoundAudit:
    waiting = [request.attempt for request in attempts if request.status == 'issued']
    waiting.extend(f'desk:{desk}' for desk in session.roster.names if desk not in paper_views)
    if waiting:
        return RoundAudit(tuple(waiting), [], ())

    expected = {request.attempt: request.outcome['receipt']
                for request in attempts if request.status == 'printed'}
    actual = {}
    clues = edition.by_clue()
    for desk in session.roster.names:
        numbers = set()
        for paper in paper_views[desk]:
            attempt, number = paper['attempt'], paper['paper_no']
            clue = clues.get(paper['clue_id'])
            if (paper.get('desk') != desk or paper.get('round_id') != session.round_id
                    or paper.get('edition_id') != edition.edition_id
                    or clue is None or paper['supports'] != list(clue.supports) or paper['text'] != clue.text
                    or type(number) is not int or number < 1 or number in numbers or attempt in actual):
                waiting.append(f'origin:{attempt}')
            numbers.add(number)
            actual[attempt] = paper
    for attempt in sorted(expected.keys() | actual.keys()):
        if expected.get(attempt) != actual.get(attempt):
            waiting.append(f'receipt:{attempt}')
    if waiting:
        return RoundAudit(tuple(waiting), [], ())
    desks = order_papers(session, paper_views)
    return RoundAudit((), desks, paper_candidates(edition, desks))
