from proof.repository import EditionRepository
from rounds.roster import validate_roster
from rounds.session import SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier, positive_integer


def open_round(store: ReviewStore, round_id, edition_id, desks, available_desks, separated=False):
    round_id = identifier(round_id, 'invalid_round')
    edition_id = positive_integer(edition_id, 'invalid_edition')
    roster = validate_roster(desks)
    if type(separated) is not bool:
        raise BusinessError('invalid_separated')
    with store.transaction(write=True) as conn:
        sessions = SessionRepository(conn)
        stored = sessions.find(round_id)
        if stored is not None:
            if (stored.edition_id, stored.roster, stored.separated) != (edition_id, roster, separated):
                raise BusinessError('round_conflict', 409)
            return stored
        EditionRepository(conn).read(edition_id)
        if set(roster.names) - available_desks.keys():
            raise BusinessError('desk_not_configured', 404)
        return sessions.insert(round_id, edition_id, roster, separated)
