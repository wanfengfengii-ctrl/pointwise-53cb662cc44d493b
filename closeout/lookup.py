from closeout.archive import CloseoutArchive
from rounds.store import BusinessError, ReviewStore, identifier


def read_report(store: ReviewStore, close_id):
    close_id = identifier(close_id, 'invalid_close')
    with store.transaction(write=True) as conn:
        archive = CloseoutArchive(conn)
        report = archive.find(close_id)
        if report is None or report.snapshot is None:
            raise BusinessError('report_not_found', 404)
        if not report.collected:
            archive.record_read(close_id)
        return {'status': 'closed', 'report': report.snapshot}
