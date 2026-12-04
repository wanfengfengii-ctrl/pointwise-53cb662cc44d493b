from proof.repository import EditionRepository, FrozenEdition
from rounds.session import RoundSession, SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier


def reveal_payload(session: RoundSession, edition: FrozenEdition) -> dict:
    return {
        'status': 'revealed',
        'round_id': session.round_id,
        'edition_id': edition.edition_id,
        'reveal_id': session.reveal_id,
        'correct_source': edition.catalog.correct_source,
    }


def reveal_round(store: ReviewStore, round_id, reveal_id):
    round_id = identifier(round_id, 'invalid_round')
    reveal_id = identifier(reveal_id, 'invalid_reveal')
    with store.transaction(write=True) as conn:
        sessions = SessionRepository(conn)
        session = sessions.require(round_id)
        if session.reveal_id is None:
            session = sessions.mark_revealed(round_id, reveal_id)
        elif session.reveal_id != reveal_id:
            raise BusinessError('reveal_conflict', 409)
        edition = EditionRepository(conn).read(session.edition_id)
        return reveal_payload(session, edition)
