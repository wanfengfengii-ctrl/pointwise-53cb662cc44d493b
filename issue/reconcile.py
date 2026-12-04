from issue.requests import RequestRepository
from paper.receipts import permit_origin
from rounds.session import SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier


def reconcile_attempt(store: ReviewStore, attempt: str, outcome) -> dict:
    with store.transaction(write=True) as conn:
        repository = RequestRepository(conn)
        request = repository.find_attempt(attempt)
        if request is None:
            raise BusinessError('attempt_not_found', 404)
        if outcome is None or outcome == {'status': 'pending'}:
            return request.outcome or {'status': 'pending', 'attempt': attempt}
        if not isinstance(outcome, dict) or outcome.keys() != {'status', 'receipt'}:
            raise BusinessError('invalid_desk_evidence', 409)
        status, receipt = outcome['status'], outcome['receipt']
        if status not in ('printed', 'voided') or not isinstance(receipt, dict):
            raise BusinessError('invalid_desk_evidence', 409)
        expected = permit_origin(request.permit)
        if status == 'printed':
            number = receipt.get('paper_no')
            if type(number) is not int or number < 1:
                raise BusinessError('invalid_desk_evidence', 409)
            expected['paper_no'] = number
        if receipt != expected or type(receipt.get('edition_id')) is not int:
            raise BusinessError('desk_evidence_conflict', 409)
        if request.outcome is not None:
            if request.outcome != outcome:
                raise BusinessError('desk_evidence_conflict', 409)
            return request.outcome
        repository.save_outcome(attempt, outcome)
        return outcome


def read_request_outcome(store: ReviewStore, round_id, request_id) -> dict:
    round_id = identifier(round_id, 'invalid_round')
    request_id = identifier(request_id, 'invalid_request')
    with store.transaction() as conn:
        SessionRepository(conn).require(round_id)
        request = RequestRepository(conn).find(round_id, request_id)
        if request is None:
            raise BusinessError('request_not_found', 404)
        if request.status == 'issued':
            return {'status': 'pending', 'attempt': request.attempt}
        return request.result()
