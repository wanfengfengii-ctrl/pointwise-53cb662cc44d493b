import hmac
import json
from dataclasses import asdict, dataclass

from rounds.store import BusinessError, identifier


DEPARTURE_FIELDS = ('round_id', 'move_id', 'visitor_id', 'edition_id', 'east', 'west', 'papers')


def _seal(key: bytes, payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    return hmac.digest(key, encoded, 'sha256').hex()


def seal_object(key: bytes, payload: dict) -> str:
    return _seal(key, payload)


def make_departure(key: bytes, *, round_id: str, move_id: str, visitor_id: str,
                   edition_id: int, east: str, west: str, papers: list[dict]) -> dict:
    identifier(round_id, 'invalid_round')
    identifier(move_id, 'invalid_move')
    identifier(visitor_id, 'invalid_visitor')
    identifier(east, 'invalid_desk')
    identifier(west, 'invalid_desk')
    if east == west:
        raise BusinessError('duplicate_desk')
    if type(edition_id) is not int or not 1 <= edition_id <= 2**63 - 1:
        raise BusinessError('invalid_edition')
    if not isinstance(papers, list):
        raise BusinessError('invalid_departure_papers')
    body = {
        'round_id': round_id,
        'move_id': move_id,
        'visitor_id': visitor_id,
        'edition_id': edition_id,
        'east': east,
        'west': west,
        'papers': papers,
    }
    return {**body, 'seal': _seal(key, body)}


def verify_departure(key: bytes, value) -> dict:
    """核验离席原执的签名与基本结构，返回不含 seal 的业务字段。篡改即 409。"""
    if not isinstance(value, dict):
        raise BusinessError('invalid_departure', 409)
    payload = value.copy()
    seal = payload.pop('seal', None)
    if not isinstance(seal, str) or len(seal) != 64 or not seal.isascii():
        raise BusinessError('invalid_departure', 409)
    if not hmac.compare_digest(seal, _seal(key, payload)):
        raise BusinessError('departure_seal_conflict', 409)
    try:
        round_id = identifier(payload['round_id'], 'invalid_departure')
        move_id = identifier(payload['move_id'], 'invalid_departure')
        visitor_id = identifier(payload['visitor_id'], 'invalid_departure')
        east = identifier(payload['east'], 'invalid_departure')
        west = identifier(payload['west'], 'invalid_departure')
        edition_id = payload['edition_id']
        papers = payload['papers']
    except (KeyError, TypeError):
        raise BusinessError('invalid_departure', 409) from None
    if type(edition_id) is not int or not 1 <= edition_id <= 2**63 - 1 or east == west:
        raise BusinessError('invalid_departure', 409)
    if not isinstance(papers, list):
        raise BusinessError('invalid_departure', 409)
    for paper in papers:
        if not isinstance(paper, dict):
            raise BusinessError('invalid_departure', 409)
        for field in ('round_id', 'desk', 'request_id', 'attempt', 'clue_id', 'text'):
            if not isinstance(paper.get(field), str):
                raise BusinessError('invalid_departure_paper', 409)
        if type(paper.get('edition_id')) is not int or type(paper.get('paper_no')) is not int:
            raise BusinessError('invalid_departure_paper', 409)
        supports = paper.get('supports')
        if not isinstance(supports, list) or not all(isinstance(member, str) for member in supports):
            raise BusinessError('invalid_departure_paper', 409)
    return {field: payload[field] for field in DEPARTURE_FIELDS}


@dataclass(frozen=True)
class AdmissionReceipt:
    round_id: str
    move_id: str
    visitor_id: str
    edition_id: int
    east: str
    west: str


def admission_response(departure: dict) -> dict:
    receipt = AdmissionReceipt(
        round_id=departure['round_id'], move_id=departure['move_id'],
        visitor_id=departure['visitor_id'], edition_id=departure['edition_id'],
        east=departure['east'], west=departure['west'],
    )
    return {'status': 'admitted', 'receipt': asdict(receipt)}
