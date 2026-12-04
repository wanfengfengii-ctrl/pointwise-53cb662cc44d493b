import json

from issue.candidates import move_guaranteed_safe
from paper.desk import DeskLedger
from paper.receipts import read_receipt
from proof.catalog import CandidateCatalog
from rounds.seat_receipt import admission_response, make_departure, verify_departure
from rounds.store import BusinessError, identifier


class SeatLedgerRepository:
    def __init__(self, conn):
        self.conn = conn

    def find_adjudication(self, round_id: str, move_id: str):
        return self.conn.execute(
            'SELECT * FROM seat_adjudications WHERE round_id = ? AND move_id = ?',
            (round_id, move_id)).fetchone()

    def save_adjudication(self, round_id: str, move_id: str, visitor_id: str, status: str,
                          departure: dict | None, response: dict) -> None:
        self.conn.execute('''
            INSERT INTO seat_adjudications
                (round_id, move_id, visitor_id, status, departure, response)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (round_id, move_id, visitor_id, status,
              json.dumps(departure, sort_keys=True, separators=(',', ':'), allow_nan=False)
              if departure is not None else None,
              json.dumps(response, sort_keys=True, separators=(',', ':'), allow_nan=False)))

    def find_admission(self, round_id: str, move_id: str):
        return self.conn.execute(
            'SELECT * FROM seat_admissions WHERE round_id = ? AND move_id = ?',
            (round_id, move_id)).fetchone()

    def save_admission(self, round_id: str, move_id: str, departure: dict, response: dict) -> None:
        self.conn.execute('''
            INSERT INTO seat_admissions (round_id, move_id, departure, response)
            VALUES (?, ?, ?, ?)
        ''', (round_id, move_id,
              json.dumps(departure, sort_keys=True, separators=(',', ':'), allow_nan=False),
              json.dumps(response, sort_keys=True, separators=(',', ':'), allow_nan=False)))


def _validate_basis(basis) -> tuple[tuple[str, ...], list[dict], list[list[str]]]:
    if not isinstance(basis, dict):
        raise BusinessError('invalid_seat_basis', 400)
    candidates = basis.get('candidates')
    if (not isinstance(candidates, list) or not candidates
            or not all(isinstance(item, str) and item for item in candidates)):
        raise BusinessError('invalid_seat_basis', 400)
    west_papers = basis.get('west_papers')
    if west_papers is None:
        west_papers = []
    if not isinstance(west_papers, list) or not all(
            isinstance(paper, dict) and isinstance(paper.get('supports'), list)
            and all(isinstance(member, str) for member in paper['supports']) for paper in west_papers):
        raise BusinessError('invalid_seat_basis', 400)
    west_permits = basis.get('west_permits')
    if west_permits is None:
        west_permits = []
    if not isinstance(west_permits, list):
        raise BusinessError('invalid_seat_basis', 400)
    permit_supports = []
    for permit in west_permits:
        if not isinstance(permit, dict) or not isinstance(permit.get('supports'), list) \
                or not all(isinstance(member, str) for member in permit['supports']):
            raise BusinessError('invalid_seat_basis', 400)
        permit_supports.append(permit['supports'])
    return tuple(candidates), west_papers, permit_supports


def adjudicate_seat_move(ledger: DeskLedger, key: bytes, *, round_id, move_id, visitor_id,
                          edition_id, east, west, basis) -> dict:
    """东台现场裁决：读本站离席时点的全部实纸，合看讲评台交接的西台实纸与
    仍可兑现许可，按统一在途口径决定放行或拒绝。成功时签发并持久化离席首执。"""
    round_id = identifier(round_id, 'invalid_round')
    move_id = identifier(move_id, 'invalid_move')
    visitor_id = identifier(visitor_id, 'invalid_visitor')
    if type(edition_id) is not int or not 1 <= edition_id <= 2**63 - 1:
        raise BusinessError('invalid_seat_basis', 400)
    if east != ledger.desk:
        raise BusinessError('seat_handoff_desk_conflict', 409)
    west = identifier(west, 'invalid_desk')
    if west == ledger.desk:
        raise BusinessError('duplicate_desk')
    candidates, west_papers, west_permit_supports = _validate_basis(basis)
    catalog = CandidateCatalog(candidates, candidates[0])

    with ledger.write_transaction() as conn:
        repository = SeatLedgerRepository(conn)
        existing = repository.find_adjudication(round_id, move_id)
        if existing is not None:
            if existing['visitor_id'] != visitor_id:
                raise BusinessError('move_param_conflict', 409)
            return json.loads(existing['response'])

        east_papers = [read_receipt(record)['receipt']
                       for record in ledger.list_printed(round_id, conn)]
        if move_guaranteed_safe(catalog, east_papers, west_papers, west_permit_supports):
            departure = make_departure(
                key, round_id=round_id, move_id=move_id, visitor_id=visitor_id,
                edition_id=edition_id, east=ledger.desk, west=west, papers=east_papers)
            envelope = {'status': 'departed', 'departure': departure}
            repository.save_adjudication(round_id, move_id, visitor_id, 'departed',
                                         departure, envelope)
            return envelope

        envelope = {'status': 'rejected'}
        repository.save_adjudication(round_id, move_id, visitor_id, 'rejected', None, envelope)
        return envelope


def admit_seat_departure(ledger: DeskLedger, key: bytes, departure) -> dict:
    """西台凭离席原执接纳；签名核验、台席绑定与重复复领均在本站完成，
    讲评台不可达或已揭晓不影响办理。"""
    payload = verify_departure(key, departure)
    if payload['west'] != ledger.desk:
        raise BusinessError('departure_wrong_desk', 409)
    with ledger.write_transaction() as conn:
        repository = SeatLedgerRepository(conn)
        existing = repository.find_admission(payload['round_id'], payload['move_id'])
        if existing is not None:
            return json.loads(existing['response'])
        response = admission_response(payload)
        repository.save_admission(payload['round_id'], payload['move_id'], departure, response)
        return response
