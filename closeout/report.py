from closeout.archive import CloseoutArchive
from closeout.audit import RoundAudit, audit_round
from issue.requests import RequestRepository
from proof.repository import EditionRepository, FrozenEdition
from rounds.reveal import reveal_payload
from rounds.session import RoundSession, SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier


def build_report(close_id: str, session: RoundSession, edition: FrozenEdition, audit: RoundAudit) -> dict:
    return {
        'close_id': close_id,
        'round_id': session.round_id,
        'edition_id': edition.edition_id,
        'reveal': reveal_payload(session, edition),
        'desks': audit.desks,
        'common_candidates': list(audit.common_candidates),
    }


def close_round(store: ReviewStore, round_id, close_id, collect_papers):
    round_id = identifier(round_id, 'invalid_round')
    close_id = identifier(close_id, 'invalid_close')
    with store.transaction(write=True) as conn:
        session = SessionRepository(conn).require(round_id)
        if session.phase == 'blind':
            raise BusinessError('round_not_revealed', 409)
        binding = CloseoutArchive(conn).bind_number(close_id, round_id)
        if binding.snapshot is not None:
            return {'status': 'closed', 'report': binding.snapshot}

    views = collect_papers(session)

    with store.transaction(write=True) as conn:
        sessions = SessionRepository(conn)
        session = sessions.require(round_id)
        archive = CloseoutArchive(conn)
        binding = archive.bind_number(close_id, round_id)
        if binding.snapshot is not None:
            return {'status': 'closed', 'report': binding.snapshot}
        edition = EditionRepository(conn).read(session.edition_id)
        attempts = RequestRepository(conn).list_round_attempts(round_id)
        audit = audit_round(session, edition, attempts, views)
        if audit.waiting:
            return {'status': 'pending', 'close_id': close_id, 'waiting': list(audit.waiting)}
        report = build_report(close_id, session, edition, audit)
        archive.save(close_id, report)
        sessions.mark_closed(round_id)
        return {'status': 'closed', 'report': report}
