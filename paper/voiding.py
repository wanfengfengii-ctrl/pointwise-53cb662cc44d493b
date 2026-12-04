from issue.grants import GrantPermit
from paper.desk import DeskLedger, validate_desk_scope
from paper.receipts import read_receipt
from rounds.store import BusinessError


def void_attempt(ledger: DeskLedger, permit: GrantPermit) -> dict:
    validate_desk_scope(ledger, permit)
    with ledger.write_transaction() as conn:
        record = ledger.read_attempt(conn, permit)
        if record is None:
            record = ledger.record_void(conn, permit)
        return read_receipt(record)


def resolve_paper(ledger: DeskLedger, key: bytes, permit, action) -> dict:
    verified = GrantPermit.verify(key, permit)
    validate_desk_scope(ledger, verified)
    if action == 'query':
        return read_receipt(ledger.query(verified))
    if action == 'void':
        return void_attempt(ledger, verified)
    raise BusinessError('invalid_resolution_action')
