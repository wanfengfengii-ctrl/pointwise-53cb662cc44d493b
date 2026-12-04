from dataclasses import dataclass, replace

from issue.requests import RequestRepository
from rounds.session import RoundSession


@dataclass(frozen=True)
class RoundExposure:
    printed: tuple[str, ...]
    possible: tuple[str, ...]


def _exposure_from_requests(requests) -> RoundExposure:
    printed = []
    possible = []
    for request in requests:
        if request.status == 'printed':
            printed.append(request.outcome['receipt']['clue_id'])
        elif request.status == 'issued':
            possible.append(request.permit['clue_id'])
    return RoundExposure(tuple(printed), tuple(possible))


def load_round_exposure(repository: RequestRepository, round_id: str) -> RoundExposure:
    return _exposure_from_requests(repository.list_round_attempts(round_id))


def load_desk_exposure(repository: RequestRepository, round_id: str, desk: str) -> RoundExposure:
    """隔席轮中每个席位只按本站的实纸与仍可兑现的许可保留自己的候选。"""
    requests = [request for request in repository.list_round_attempts(round_id) if request.desk == desk]
    return _exposure_from_requests(requests)


def load_issue_exposure(repository: RequestRepository, session: RoundSession, desk: str,
                         departure_papers: list[dict] | None = None) -> RoundExposure:
    if not session.separated:
        return load_round_exposure(repository, session.round_id)
    exposure = load_desk_exposure(repository, session.round_id, desk)
    if departure_papers:
        # 核实成功后，西台发证把离席首执所载东纸作为已确定的实纸约束并入。
        east_clues = tuple(paper['clue_id'] for paper in departure_papers
                           if isinstance(paper, dict) and isinstance(paper.get('clue_id'), str))
        if east_clues:
            exposure = replace(exposure, printed=exposure.printed + east_clues)
    return exposure
