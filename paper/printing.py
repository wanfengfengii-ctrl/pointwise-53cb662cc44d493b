from issue.grants import GrantPermit
from paper.desk import DeskLedger, validate_desk_scope
from paper.receipts import read_receipt
from rounds.store import BusinessError


def print_paper(ledger: DeskLedger, key: bytes, permit) -> dict:
    verified = GrantPermit.verify(key, permit)
    validate_desk_scope(ledger, verified)
    with ledger.write_transaction() as conn:
        record = ledger.read_attempt(conn, verified)
        if record is None:
            record = ledger.record_print(conn, verified)
        elif record.paper_no is None:
            raise BusinessError('attempt_voided', 409)
        return read_receipt(record)
