import hmac
import json
import secrets
from dataclasses import asdict, dataclass

from issue.candidates import select_clue
from issue.exposure import load_issue_exposure
from issue.requests import ClueRequest, RequestRepository, match_request
from proof.repository import EditionRepository
from rounds.roster import require_bound_desk
from rounds.seat_moves import SeatMoveRepository
from rounds.session import SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier, positive_integer


def _seal(key: bytes, payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    return hmac.digest(key, encoded, 'sha256').hex()


@dataclass(frozen=True)
class GrantPermit:
    round_id: str
    desk: str
    request_id: str
    attempt: str
    edition_id: int
    clue_id: str
    text: str
    supports: list[str]

    def sign(self, key: bytes) -> dict:
        payload = asdict(self)
        return {**payload, 'seal': _seal(key, payload)}

    @classmethod
    def verify(cls, key: bytes, value) -> 'GrantPermit':
        if not isinstance(value, dict):
            raise BusinessError('invalid_permit')
        payload = value.copy()
        seal = payload.pop('seal', None)
        if not isinstance(seal, str) or len(seal) != 64 or not seal.isascii():
            raise BusinessError('invalid_permit')
        if not hmac.compare_digest(seal, _seal(key, payload)):
            raise BusinessError('invalid_permit', 409)
        try:
            permit = cls(**payload)
        except TypeError:
            raise BusinessError('invalid_permit') from None
        for field in ('round_id', 'desk', 'request_id', 'attempt', 'clue_id'):
            identifier(getattr(permit, field), 'invalid_permit')
        positive_integer(permit.edition_id, 'invalid_permit')
        if not isinstance(permit.text, str) or not isinstance(permit.supports, list):
            raise BusinessError('invalid_permit')
        for member in permit.supports:
            identifier(member, 'invalid_permit')
        return permit


def issue_clue(store: ReviewStore, key: bytes, round_id, desk, request_id, alternatives):
    round_id = identifier(round_id, 'invalid_round')
    desk = identifier(desk, 'invalid_desk')
    request_id = identifier(request_id, 'invalid_request')
    if not isinstance(alternatives, list):
        raise BusinessError('invalid_alternatives')
    ordered = tuple(identifier(item, 'invalid_clue_id') for item in alternatives)
    with store.transaction(write=True) as conn:
        session = SessionRepository(conn).require(round_id)
        repository = RequestRepository(conn)
        stored = repository.find(round_id, request_id)
        if stored is not None:
            match_request(stored, desk, ordered)
            if stored.status != 'pending':
                return stored.result()
        require_bound_desk(session.roster, desk)
        if session.phase != 'blind':
            raise BusinessError('round_not_blind', 409)

        edition = EditionRepository(conn).read(session.edition_id)
        clues = edition.by_clue()
        if any(name not in clues for name in ordered):
            raise BusinessError('unknown_clue')
        departure_papers = None
        if session.separated and desk == session.roster.second:
            departed = SeatMoveRepository(conn).find_departed(round_id)
            if departed is not None and departed.departure is not None:
                departure_papers = departed.departure.get('papers')
        exposure = load_issue_exposure(repository, session, desk, departure_papers)
        status, clue = select_clue(edition.catalog, clues, exposure, ordered)
        signed_permit = None
        if clue is not None:
            permit = GrantPermit(round_id, desk, request_id, secrets.token_hex(16), edition.edition_id,
                                 clue.clue_id, clue.text, list(clue.supports))
            signed_permit = permit.sign(key)
        request = ClueRequest(round_id, request_id, desk, ordered, status, signed_permit)
        repository.remember(request)
        return request.result()


def read_issued_attempt(store: ReviewStore, round_id, desk, attempt) -> ClueRequest:
    round_id = identifier(round_id, 'invalid_round')
    desk = identifier(desk, 'invalid_desk')
    attempt = identifier(attempt, 'invalid_attempt')
    with store.transaction() as conn:
        session = SessionRepository(conn).require(round_id)
        require_bound_desk(session.roster, desk)
        request = RequestRepository(conn).find_attempt(attempt)
        if request is None:
            raise BusinessError('attempt_not_found', 404)
        if (request.round_id, request.desk) != (round_id, desk):
            raise BusinessError('attempt_scope_conflict', 409)
        return request
