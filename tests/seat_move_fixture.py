from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock
import json
import tempfile
import unittest

from rounds.http import post_json
from tests.fixtures import Site, sample


class ForwardingStep:
    def __init__(self, pause, drop):
        self.arrived = Event()
        self.release = Event()
        self.forwarded = Event()
        self.response = None
        self.drop = drop
        if not pause:
            self.release.set()


class ControlledSite(Site):
    def __init__(self, root, resources):
        self._steps = {}
        self._steps_lock = Lock()
        super().__init__(root, resources)

    @contextmanager
    def one_hop(self, desk, route, *, pause=False, drop=False):
        key = (desk, route)
        step = ForwardingStep(pause, drop)
        with self._steps_lock:
            if key in self._steps:
                raise RuntimeError(f"A forwarding rule is already armed for {key}")
            self._steps[key] = step
        try:
            yield step
        finally:
            with self._steps_lock:
                if self._steps.get(key) is step:
                    del self._steps[key]
            step.release.set()

    def _take_step(self, desk, route):
        with self._steps_lock:
            return self._steps.pop((desk, route), None)

    def proxy(self, desk):
        site = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, status, result):
                data = json.dumps(result).encode("ascii")
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    self.close_connection = True

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                step = site._take_step(desk, self.path)
                if step is not None:
                    step.arrived.set()
                    if not step.release.wait(8):
                        self.reply(504, {"error": "fixture_gate_timeout"})
                        return
                try:
                    status, result = post_json(site.desk_links[desk], self.path, body, timeout=5)
                except (OSError, HTTPException, ValueError):
                    self.reply(502, {"error": "fixture_upstream_unavailable"})
                    return
                if step is not None:
                    step.response = (status, result)
                    step.forwarded.set()
                    if step.drop:
                        self.close_connection = True
                        return
                self.reply(status, result)

            def log_message(self, format, *args):
                pass

        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


class ProxySmokeTest(unittest.TestCase):
    def test_pause_and_drop_after_real_print(self):
        with tempfile.TemporaryDirectory(prefix="desk-hop-") as directory, ExitStack() as resources:
            site = ControlledSite(Path(directory), resources)

            def call(url, route, body):
                status, result = post_json(url, route, body)
                self.assertEqual(status, 200, result)
                return result

            edition = call(site.review_url, "/proof_publish", sample())["edition_id"]
            call(site.review_url, "/round_open", {"round_id": "morning", "edition_id": edition,
                                                "desks": ["east", "west"]})
            grant = call(site.review_url, "/clue_issue", {"round_id": "morning", "desk": "east",
                                                        "request_id": "E", "alternatives": ["东线"]})
            body = {"permit": grant["permit"]}
            east_url = site.desk_urls["east"]
            with ThreadPoolExecutor(max_workers=1) as worker, site.one_hop(
                    "east", "/paper_print", pause=True, drop=True) as step:
                reply = worker.submit(post_json, east_url, "/paper_print", body, timeout=10)
                self.assertTrue(step.arrived.wait(4))
                self.assertEqual(call(east_url, "/round_papers", {"round_id": "morning"})["papers"], [])
                step.release.set()
                self.assertTrue(step.forwarded.wait(6))
                with self.assertRaises(RemoteDisconnected):
                    reply.result(timeout=3)
            status, original = step.response
            self.assertEqual(status, 200, original)
            self.assertEqual(original["status"], "printed")
            self.assertEqual(original["receipt"]["paper_no"], 1)
            site.restart_desk("east")
            self.assertEqual(call(east_url, "/paper_print", body), original)
            self.assertEqual(call(east_url, "/round_papers", {"round_id": "morning"})["papers"],
                             [original["receipt"]])
