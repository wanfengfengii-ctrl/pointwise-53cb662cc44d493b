from dataclasses import asdict, dataclass, fields

from paper.desk import DeskAttempt, DeskLedger
from rounds.store import identifier


@dataclass(frozen=True)
class VoidReceipt:
    round_id: str
    desk: str
    request_id: str
    attempt: str
    edition_id: int
    clue_id: str
    text: str
    supports: list[str]


@dataclass(frozen=True)
class PaperReceipt(VoidReceipt):
    paper_no: int


def permit_origin(payload: dict) -> dict:
    return {field.name: payload[field.name] for field in fields(VoidReceipt)}


def read_receipt(record: DeskAttempt | None) -> dict:
    if record is None:
        return {'status': 'pending'}
    origin = permit_origin(vars(record.permit))
    if record.paper_no is None:
        return {'status': 'voided', 'receipt': asdict(VoidReceipt(**origin))}
    return {'status': 'printed', 'receipt': asdict(PaperReceipt(**origin, paper_no=record.paper_no))}


def list_round_receipts(ledger: DeskLedger, round_id: str) -> list[dict]:
    round_id = identifier(round_id, 'invalid_round')
    return [read_receipt(record)['receipt'] for record in ledger.list_printed(round_id)]
