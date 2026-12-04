from dataclasses import dataclass

from rounds.store import BusinessError, identifier


@dataclass(frozen=True)
class DeskRoster:
    first: str
    second: str

    @property
    def names(self) -> tuple[str, str]:
        return self.first, self.second


def validate_roster(value) -> DeskRoster:
    if not isinstance(value, list) or len(value) != 2:
        raise BusinessError('two_desks_required')
    first, second = (identifier(item, 'invalid_desk') for item in value)
    if first == second:
        raise BusinessError('duplicate_desk')
    return DeskRoster(first, second)


def require_bound_desk(roster: DeskRoster, desk: str) -> None:
    if desk not in roster.names:
        raise BusinessError('desk_not_bound', 409)
