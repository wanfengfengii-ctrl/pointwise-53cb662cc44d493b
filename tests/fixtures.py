import json
import tempfile
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from paper.desk import DeskLedger
from rounds.http import SAMPLE, background_server, make_desk_server, make_review_server, post_json
from rounds.store import ReviewStore


def sample():
    return json.loads(SAMPLE.read_text(encoding='utf-8'))


class Site:
    def __init__(self, root: Path, resources: ExitStack):
        self.root = root
        self.key = bytes(range(32))
        (root / 'local.key').write_text(self.key.hex(), encoding='ascii')
        self.desk_links = {}
        self.blocked_queries = set()
        self.drop_after_print = set()
        self.forwarded_dropped_prints = 0
        self.desk_servers = {desk: ExitStack() for desk in ('east', 'west')}
        self.review_server = ExitStack()
        resources.callback(self.review_server.close)
        self.desk_urls = {}
        for desk, stack in self.desk_servers.items():
            resources.callback(stack.close)
            self.restart_desk(desk)
            self.desk_urls[desk] = resources.enter_context(background_server(self.proxy(desk)))
        self.restart_review()

    def restart_review(self):
        self.review_server.close()
        server = make_review_server(ReviewStore(self.root / 'review.sqlite3'), self.key, self.desk_urls)
        self.review_url = self.review_server.enter_context(background_server(server))

    def restart_desk(self, desk):
        stack = self.desk_servers[desk]
        stack.close()
        ledger = DeskLedger(self.root / f'{desk}.sqlite3', desk)
        self.desk_links[desk] = stack.enter_context(background_server(make_desk_server(ledger, self.key)))

    def proxy(self, desk):
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if (desk in site.blocked_queries and self.path == '/attempt_evidence'
                        and body['action'] == 'query'):
                    status, result = 503, {'error': 'temporarily_unreachable'}
                else:
                    status, result = post_json(site.desk_links[desk], self.path, body)
                    if (self.path == '/paper_print' and desk in site.drop_after_print
                            and status == 200 and result['status'] == 'printed'):
                        site.drop_after_print.remove(desk)
                        site.forwarded_dropped_prints += 1
                        self.close_connection = True
                        return
                data = json.dumps(result).encode('ascii')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):
                pass

        return ThreadingHTTPServer(('127.0.0.1', 0), Handler)


class HttpCase(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        root = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix='open-day-test-')))
        self.site = Site(root, resources)

    def review(self, route, *, status=200, **values):
        actual, result = post_json(self.site.review_url, '/' + route, values)
        self.assertEqual(actual, status, result)
        return result

    def desk(self, name, route, *, status=200, **values):
        actual, result = post_json(self.site.desk_urls[name], '/' + route, values)
        self.assertEqual(actual, status, result)
        return result

    def open_sample(self, round_id='morning', edition_id=None):
        if edition_id is None:
            edition_id = self.review('proof_publish', **sample())['edition_id']
        opened = self.review('round_open', round_id=round_id, edition_id=edition_id, desks=['east', 'west'])
        self.assertEqual(opened['phase'], 'blind')
        return edition_id

    def issue(self, desk, request_id, alternatives, round_id='morning', *, status=200):
        return self.review('clue_issue', round_id=round_id, desk=desk, request_id=request_id,
                           alternatives=alternatives, status=status)

    def print_grant(self, grant, *, status=200):
        permit = grant['permit']
        return self.desk(permit['desk'], 'paper_print', permit=permit, status=status)

    def resolve(self, grant, action='query', *, status=200):
        permit = grant['permit']
        return self.review('paper_resolve', round_id=permit['round_id'], desk=permit['desk'],
                           attempt=permit['attempt'], action=action, status=status)

    def live(self, round_id='morning'):
        result = self.review('round_papers', round_id=round_id)
        self.assertEqual(result['status'], 'live')
        return result


def paper_order(view):
    return {desk['desk']: [(paper['request_id'], paper['clue_id'], paper['paper_no']) for paper in desk['papers']]
            for desk in view['desks']}
