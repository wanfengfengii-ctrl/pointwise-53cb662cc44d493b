from dataclasses import dataclass

from issue.requests import RequestRepository


@dataclass(frozen=True)
class RoundExposure:
    printed: tuple[str, ...]
    possible: tuple[str, ...]


def load_round_exposure(repository: RequestRepository, round_id: str) -> RoundExposure:
    printed = []
    possible = []
    for request in repository.list_round_attempts(round_id):
        if request.status == 'printed':
            printed.append(request.outcome['receipt']['clue_id'])
        elif request.status == 'issued':
            possible.append(request.permit['clue_id'])
    return RoundExposure(tuple(printed), tuple(possible))
