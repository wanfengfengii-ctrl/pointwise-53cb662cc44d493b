import argparse
import http.client
import inspect
import json
import logging
import os
import secrets
import tempfile
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from closeout.audit import order_papers, paper_candidates
from closeout.lookup import read_report
from closeout.report import close_round
from issue.candidates import move_guaranteed_safe
from issue.grants import issue_clue, read_issued_attempt
from issue.reconcile import read_request_outcome, reconcile_attempt
from issue.requests import RequestRepository
from paper.desk import DeskLedger
from paper.printing import print_paper
from paper.receipts import list_round_receipts
from paper.seat import admit_seat_departure, adjudicate_seat_move
from paper.voiding import resolve_paper
from proof.edition import publish_edition
from proof.repository import EditionRepository
from rounds.opening import open_round
from rounds.reveal import reveal_round
from rounds.seat_moves import SeatMoveRepository
from rounds.seat_receipt import verify_departure
from rounds.session import SessionRepository
from rounds.store import BusinessError, ReviewStore, identifier


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'open-day.json'
LOG = logging.getLogger(__name__)


def _json_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError('duplicate JSON member')
        result[name] = value
    return result


def _bad_constant(value):
    raise ValueError(f'invalid JSON constant {value}')


def _read_json(raw):
    return json.loads(raw, object_pairs_hook=_json_object, parse_constant=_bad_constant)


def make_server(routes, port=0):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, result):
            body = json.dumps(result, allow_nan=False).encode('ascii')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def read_arguments(self, target):
            try:
                size = int(self.headers.get('Content-Length', ''))
                if not 1 <= size <= 1024 * 1024:
                    raise ValueError('invalid body size')
                values = _read_json(self.rfile.read(size))
                if not isinstance(values, dict):
                    raise ValueError('expected object')
                inspect.signature(target).bind(**values)
            except (ValueError, TypeError, RecursionError):
                raise BusinessError('invalid_body') from None
            return values

        def do_POST(self):
            target = routes.get(self.path)
            if target is None:
                self.send_json(404, {'error': 'route_not_found'})
                return
            try:
                result = target(**self.read_arguments(target))
            except BusinessError as error:
                self.send_json(error.status, {'error': error.code})
            except Exception:
                LOG.exception('Request failed on %s', self.path)
                self.send_json(500, {'error': 'internal_error'})
            else:
                self.send_json(200, result)

        def log_message(self, format, *args):
            LOG.debug(format, *args)

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def _local_port(url: str) -> int:
    parts = urlsplit(url)
    port = parts.port
    if (parts.scheme != 'http' or port is None or not 1 <= port <= 65535
            or parts.netloc != f'127.0.0.1:{port}' or parts.path not in ('', '/')
            or parts.query or parts.fragment):
        raise ValueError('expected http://127.0.0.1:PORT')
    return port


def post_json(url: str, route: str, body: dict, *, timeout=2.0) -> tuple[int, dict]:
    link = http.client.HTTPConnection('127.0.0.1', _local_port(url), timeout=timeout)
    try:
        link.request('POST', route, json.dumps(body, allow_nan=False).encode('ascii'),
                     {'Content-Type': 'application/json'})
        response = link.getresponse()
        return response.status, _read_json(response.read())
    finally:
        link.close()


class ReviewAPI:
    def __init__(self, store, key, desk_urls):
        self.store = store
        self.key = key
        self.desk_urls = dict(desk_urls)
        for desk, url in self.desk_urls.items():
            identifier(desk, 'invalid_desk')
            _local_port(url)

    def proof_publish(self, candidates, correct_source, clues):
        with self.store.transaction(write=True) as conn:
            return publish_edition(EditionRepository(conn), candidates, correct_source, clues).published()

    def round_open(self, round_id, edition_id, desks, separated=False):
        return open_round(self.store, round_id, edition_id, desks, self.desk_urls, separated).as_json()

    def _read_round(self, round_id):
        round_id = identifier(round_id, 'invalid_round')
        with self.store.transaction() as conn:
            session = SessionRepository(conn).require(round_id)
            return session, EditionRepository(conn).read(session.edition_id)

    def round_read(self, round_id):
        session, edition = self._read_round(round_id)
        return {**session.as_json(), 'previews': [preview.as_json() for preview in edition.previews]}

    def _desk_call(self, desk, route, body, *, timeout=2.0):
        url = self.desk_urls.get(desk)
        if url is None:
            return None
        try:
            status, result = post_json(url, route, body, timeout=timeout)
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            return None
        if 400 <= status < 500:
            raise BusinessError('desk_refused_evidence_request', 409)
        if status != 200 or not isinstance(result, dict):
            return None
        return result

    def _resolve(self, request, action):
        if request.outcome is not None:
            return request.outcome
        evidence = self._desk_call(request.desk, '/attempt_evidence', {'permit': request.permit, 'action': action})
        return reconcile_attempt(self.store, request.attempt, evidence)

    def _sync(self, round_id):
        with self.store.transaction() as conn:
            attempts = RequestRepository(conn).list_round_attempts(round_id)
        for request in attempts:
            if request.status == 'issued':
                try:
                    self._resolve(request, 'query')
                except BusinessError:
                    LOG.warning('Could not verify desk evidence for attempt %s', request.attempt)

    def clue_issue(self, round_id, desk, request_id, alternatives):
        self._sync(identifier(round_id, 'invalid_round'))
        return issue_clue(self.store, self.key, round_id, desk, request_id, alternatives)

    def clue_lookup(self, round_id, request_id):
        result = read_request_outcome(self.store, round_id, request_id)
        if 'attempt' not in result:
            return result
        with self.store.transaction() as conn:
            request = RequestRepository(conn).find_attempt(result['attempt'])
        return self._resolve(request, 'query')

    def paper_resolve(self, round_id, desk, attempt, action):
        if action not in ('query', 'void'):
            raise BusinessError('invalid_resolution_action')
        request = read_issued_attempt(self.store, round_id, desk, attempt)
        return self._resolve(request, action)

    def _paper_views(self, session):
        views = {}
        for desk in session.roster.names:
            try:
                result = self._desk_call(desk, '/round_papers', {'round_id': session.round_id})
            except BusinessError:
                continue
            if result is not None and result.get('desk') == desk and result.get('round_id') == session.round_id:
                papers = result.get('papers')
                if isinstance(papers, list) and all(_valid_paper_view(paper, desk, session.round_id) for paper in papers):
                    views[desk] = papers
        return views

    def round_papers(self, round_id):
        session, edition = self._read_round(round_id)
        views = self._paper_views(session)
        missing = [desk for desk in session.roster.names if desk not in views]
        if missing:
            return {'status': 'pending', 'round_id': round_id, 'unavailable': missing}
        desks = order_papers(session, views)
        return {'status': 'live', 'round_id': round_id, 'desks': desks,
                'common_candidates': list(paper_candidates(edition, desks))}

    def round_reveal(self, round_id, reveal_id):
        return reveal_round(self.store, round_id, reveal_id)

    def _collect_for_close(self, session):
        self._sync(session.round_id)
        return self._paper_views(session)

    def round_close(self, round_id, close_id):
        return close_round(self.store, round_id, close_id, self._collect_for_close)

    def report_read(self, close_id):
        return read_report(self.store, close_id)

    def seat_move(self, round_id, move_id, visitor_id):
        round_id = identifier(round_id, 'invalid_round')
        move_id = identifier(move_id, 'invalid_move')
        visitor_id = identifier(visitor_id, 'invalid_visitor')
        with self.store.transaction(write=True) as conn:
            session = SessionRepository(conn).require(round_id)
            if not session.separated:
                raise BusinessError('seat_move_not_separated', 409)
            moves = SeatMoveRepository(conn)
            stored = moves.find(round_id, move_id)
            if stored is not None:
                if stored.visitor_id != visitor_id:
                    raise BusinessError('move_param_conflict', 409)
                if stored.status == 'departed':
                    return {'status': 'departed', 'departure': stored.departure}
                if stored.status == 'rejected':
                    return {'status': 'rejected'}
            else:
                if session.phase != 'blind':
                    raise BusinessError('move_after_reveal', 409)
                if moves.find_departed(round_id) is not None:
                    raise BusinessError('move_already_departed', 409)
                if moves.find_pending(round_id) is not None:
                    return {'status': 'pending'}
                moves.insert_pending(round_id, move_id, visitor_id)
        return self._drive_seat_move(session, move_id, visitor_id)

    def _west_commitment_basis(self, session):
        """西台实纸（直读西台账）与西台仍可兑现许可（讲评台登记的 issued 请求）。"""
        west_name = session.roster.second
        west_papers = []
        try:
            result = self._desk_call(west_name, '/round_papers',
                                     {'round_id': session.round_id}, timeout=5)
        except BusinessError:
            result = None
        if (result is not None and result.get('desk') == west_name
                and result.get('round_id') == session.round_id
                and isinstance(result.get('papers'), list)):
            west_papers = [paper for paper in result['papers']
                           if _valid_paper_view(paper, west_name, session.round_id)]
        with self.store.transaction() as conn:
            requests = RequestRepository(conn).list_round_attempts(session.round_id)
            catalog = EditionRepository(conn).read(session.edition_id).catalog
        west_permits = [
            {'clue_id': request.permit['clue_id'], 'supports': request.permit['supports']}
            for request in requests
            if request.desk == west_name and request.status == 'issued' and request.permit is not None
        ]
        return catalog, west_papers, west_permits

    def _drive_seat_move(self, session, move_id, visitor_id):
        round_id = session.round_id
        self._sync(round_id)
        catalog, west_papers, west_permits = self._west_commitment_basis(session)
        handoff = {
            'round_id': round_id,
            'move_id': move_id,
            'visitor_id': visitor_id,
            'edition_id': session.edition_id,
            'east': session.roster.first,
            'west': session.roster.second,
            'basis': {
                'candidates': list(catalog.sources),
                'west_papers': west_papers,
                'west_permits': west_permits,
            },
        }
        try:
            result = self._desk_call(session.roster.first, '/seat_move', handoff, timeout=15)
        except BusinessError:
            LOG.warning('East seat_move refused handoff for %s/%s', round_id, move_id)
            return {'status': 'pending'}
        if not isinstance(result, dict) or result.get('status') not in ('rejected', 'departed', 'pending'):
            return {'status': 'pending'}
        if result['status'] == 'pending':
            return {'status': 'pending'}
        if result['status'] == 'rejected':
            with self.store.transaction(write=True) as conn:
                SeatMoveRepository(conn).mark_rejected(round_id, move_id, 'east_ruled_rejected')
            return {'status': 'rejected'}

        departure = result.get('departure')
        try:
            payload = verify_departure(self.key, departure)
        except BusinessError:
            LOG.exception('East returned unverifiable departure for %s/%s', round_id, move_id)
            return {'status': 'pending'}
        expected_binding = (round_id, move_id, visitor_id, session.edition_id,
                             session.roster.first, session.roster.second)
        if (payload['round_id'], payload['move_id'], payload['visitor_id'], payload['edition_id'],
                payload['east'], payload['west']) != expected_binding:
            LOG.warning('Departure binding mismatch for %s/%s', round_id, move_id)
            return {'status': 'pending'}
        if not all(_valid_paper_view(paper, session.roster.first, round_id)
                   for paper in payload['papers']):
            return {'status': 'pending'}

        # 裁决窗口内西台可能新申请/新出纸：讲评台用最新实况按同一口径复核，
        # 绝不放行合看不足两个版源的换席。
        _, fresh_west_papers, fresh_west_permits = self._west_commitment_basis(session)
        if not move_guaranteed_safe(
                catalog, payload['papers'], fresh_west_papers,
                [item['supports'] for item in fresh_west_permits]):
            with self.store.transaction(write=True) as conn:
                SeatMoveRepository(conn).mark_rejected(round_id, move_id, 'commitment_basis_changed')
            return {'status': 'rejected'}

        with self.store.transaction(write=True) as conn:
            SeatMoveRepository(conn).mark_departed(round_id, move_id, departure)
        return {'status': 'departed', 'departure': departure}


def _valid_paper_view(paper, desk, round_id):
    if not isinstance(paper, dict) or paper.get('desk') != desk or paper.get('round_id') != round_id:
        return False
    number, supports = paper.get('paper_no'), paper.get('supports')
    return (type(number) is int and number >= 1 and type(paper.get('edition_id')) is int
            and isinstance(supports, list) and all(isinstance(member, str) for member in supports)
            and all(isinstance(paper.get(field), str) for field in ('attempt', 'request_id', 'clue_id', 'text')))


class DeskAPI:
    def __init__(self, ledger, key):
        self.ledger = ledger
        self.key = key

    def paper_print(self, permit):
        return print_paper(self.ledger, self.key, permit)

    def attempt_evidence(self, permit, action):
        return resolve_paper(self.ledger, self.key, permit, action)

    def round_papers(self, round_id):
        return {'round_id': round_id, 'desk': self.ledger.desk, 'papers': list_round_receipts(self.ledger, round_id)}

    def seat_move(self, round_id=None, move_id=None, visitor_id=None, edition_id=None,
                  east=None, west=None, basis=None, departure=None):
        if departure is not None:
            return admit_seat_departure(self.ledger, self.key, departure)
        return adjudicate_seat_move(
            self.ledger, self.key, round_id=round_id, move_id=move_id, visitor_id=visitor_id,
            edition_id=edition_id, east=east, west=west, basis=basis)


def make_review_server(store, key, desk_urls, port=0):
    store.initialize()
    api = ReviewAPI(store, key, desk_urls)
    routes = ('proof_publish', 'round_open', 'round_read', 'clue_issue', 'clue_lookup', 'paper_resolve',
              'round_papers', 'round_reveal', 'round_close', 'report_read', 'seat_move')
    return make_server({f'/{route}': getattr(api, route) for route in routes}, port)


def make_desk_server(ledger, key, port=0):
    ledger.initialize()
    api = DeskAPI(ledger, key)
    routes = ('paper_print', 'attempt_evidence', 'round_papers', 'seat_move')
    return make_server({f'/{route}': getattr(api, route) for route in routes}, port)


def run_review_server(store, key, desk_urls, port):
    with make_review_server(store, key, desk_urls, port) as server:
        server.serve_forever()


def run_desk_server(ledger, key, port):
    with make_desk_server(ledger, key, port) as server:
        server.serve_forever()


@contextmanager
def background_server(server):
    with server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def load_key(path: Path) -> bytes:
    key = bytes.fromhex(path.read_text(encoding='ascii').strip())
    if len(key) != 32:
        raise ValueError('local key must encode 32 bytes')
    return key


def initialize_project(data: Path, sample: Path = SAMPLE) -> int:
    data.mkdir(parents=True, exist_ok=True)
    keyfile = data / 'local.key'
    try:
        descriptor = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, 'w', encoding='ascii') as stream:
            stream.write(secrets.token_hex(32) + '\n')
    load_key(keyfile)
    for desk in ('east', 'west'):
        DeskLedger(data / f'{desk}.sqlite3', desk).initialize()
    store = ReviewStore(data / 'review.sqlite3')
    store.initialize()
    with store.transaction(write=True) as conn:
        editions = EditionRepository(conn)
        number = editions.seed_number('open-day')
        if number is not None:
            return number
        values = _read_json(sample.read_text(encoding='utf-8'))
        return publish_edition(editions, **values, seed='open-day').edition_id


def demo():
    def call(url, route, **body):
        status, result = post_json(url, f'/{route}', body)
        if status != 200:
            raise RuntimeError(f'{route} returned {status}: {result}')
        return result

    with tempfile.TemporaryDirectory(prefix='print-review-') as directory, ExitStack() as stack:
        data = Path(directory)
        edition_id = initialize_project(data)
        key = load_key(data / 'local.key')
        urls = {desk: stack.enter_context(background_server(make_desk_server(DeskLedger(data / f'{desk}.sqlite3', desk), key)))
                for desk in ('east', 'west')}
        review = stack.enter_context(background_server(make_review_server(ReviewStore(data / 'review.sqlite3'), key, urls)))
        call(review, 'round_open', round_id='morning', edition_id=edition_id, desks=list(urls))
        alternatives = {'east': ['东线'], 'west': ['西首', '西备']}
        for desk, choices in alternatives.items():
            issued = call(review, 'clue_issue', round_id='morning', desk=desk, request_id=desk, alternatives=choices)
            call(urls[desk], 'paper_print', permit=issued['permit'])
        live = call(review, 'round_papers', round_id='morning')
        reveal = call(review, 'round_reveal', round_id='morning', reveal_id='show-1')
        closed = call(review, 'round_close', round_id='morning', close_id='record-1')
        report = call(review, 'report_read', close_id='record-1')['report']
        expected = {'common_candidates': ['甲', '乙'], 'west_clue': '西备'}
        actual = {'common_candidates': live['common_candidates'], 'west_clue': live['desks'][1]['papers'][0]['clue_id']}
        downstream_expected = {'revealed': '甲', 'paper_order': [['东线', 1], ['西备', 1]], 'common_candidates': ['甲', '乙']}
        downstream_actual = {'revealed': report['reveal']['correct_source'], 'common_candidates': report['common_candidates'],
                             'paper_order': [[p['clue_id'], p['paper_no']] for d in report['desks'] for p in d['papers']]}
        if (actual != expected or downstream_actual != downstream_expected or report != closed['report']
                or report['reveal'] != reveal or report['desks'] != live['desks']):
            raise RuntimeError('The printed papers and collected report disagree with the open-day example')
        scenario = {'case_id': 'v7', 'input': {'proof': _read_json(SAMPLE.read_text(encoding='utf-8')), 'alternatives': alternatives},
                    'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
                    'downstream_actual': downstream_actual,
                    'code_paths': ['issue/candidates.py', 'paper/printing.py', 'closeout/audit.py', 'closeout/report.py'],
                    'oracle': '甲乙∩甲丙只有甲，甲乙∩甲乙丙为甲乙。每台仅首次出纸一次，台内纸号均为 1。'}
        print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, sort_keys=True))


def _desk_urls(entries):
    urls = {}
    for entry in entries:
        name, separator, url = entry.partition('=')
        if not separator or name in urls:
            raise ValueError('use one --desk NAME=http://127.0.0.1:PORT per desk')
        urls[identifier(name, 'invalid_desk')] = url
        _local_port(url)
    return urls


def main(argv=None):
    parser = argparse.ArgumentParser(description='社区版画开放日盲看讲评服务')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    init.add_argument('--data', type=Path, required=True)
    init.add_argument('--sample', type=Path, default=SAMPLE)
    commands.add_parser('demo')
    for name in ('review', 'desk'):
        command = commands.add_parser(name)
        command.add_argument('--db', type=Path, required=True)
        command.add_argument('--key-file', type=Path, required=True)
        command.add_argument('--port', type=int, required=True)
        if name == 'review':
            command.add_argument('--desk', action='append', required=True)
        else:
            command.add_argument('--name', required=True)
    args = parser.parse_args(argv)
    if args.command == 'demo':
        demo()
        return
    if args.command == 'init':
        edition_id = initialize_project(args.data, args.sample)
        print(json.dumps({'edition_id': edition_id}))
        return
    try:
        key = load_key(args.key_file)
        if args.command == 'review':
            run_review_server(ReviewStore(args.db), key, _desk_urls(args.desk), args.port)
        else:
            run_desk_server(DeskLedger(args.db, args.name), key, args.port)
    except (OSError, ValueError) as error:
        parser.exit(2, f'{error}\n')
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
