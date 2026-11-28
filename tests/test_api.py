"""HTTP wire tests plus socket-free handler tests, never the live provider."""

import http.client
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.server import Handler, make_server
from app.service import TutorService
from app.store import Store


class NoNetworkModel:
    def complete_json(self, system, context):
        raise AssertionError("This HTTP smoke test must not call any model")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.store = Store(str(Path(cls.temp.name) / "test.sqlite3"))
        cls.server = make_server(Settings(port=0), TutorService(cls.store, NoNetworkModel()))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        # Some managed environments forbid even loopback client sockets. Keep the
        # wire tests explicit skips there; exercise routing separately in memory.
        try:
            probe = http.client.HTTPConnection("127.0.0.1", cls.server.server_port, timeout=3)
            try:
                probe.request("GET", "/api/health")
                probe.getresponse().read()
            finally:
                probe.close()
        except PermissionError:
            cls.server.shutdown()
            cls.server.server_close()
            cls.thread.join()
            cls.temp.cleanup()
            raise unittest.SkipTest("Local client sockets denied by sandbox; socket-free HTTP handler tests still run")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path, body=None if body is None else json.dumps(body).encode(),
                               headers=headers or {"Content-Type": "application/json"})
            result = connection.getresponse()
            return result.status, json.loads(result.read())
        finally:
            connection.close()

    def test_health_is_local_process_liveness(self):
        self.assertEqual(self.request("GET", "/api/health"), (200, {"status": "ok"}))

    def test_full_session_and_answer_demand_flow(self):
        status, session = self.request("POST", "/api/sessions", {"scenario_id": "limit-radical"})
        self.assertEqual(status, 201)
        status, current = self.request("POST", f"/api/sessions/{session['id']}/messages", {
            "text": "Дай ответ", "request_id": str(uuid4()), "expected_version": 0})
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], 1)
        self.assertNotIn("mistakes", current)
        self.assertEqual(self.request("GET", f"/api/sessions/{session['id']}")[1], current)

    def test_foreign_origin_is_blocked(self):
        status, _ = self.request("POST", "/api/sessions", {}, {"Content-Type": "application/json", "Origin": "https://attacker.example"})
        self.assertEqual(status, 403)

    def test_bad_host_is_blocked(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "attacker.example"})[0], 403)

    def test_unknown_or_missing_fields_return_client_error(self):
        self.assertEqual(self.request("POST", "/api/sessions", {"scenario_id": 15})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {"unknown": "value"})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {})[0], 400)

    def test_unknown_session_and_unknown_route(self):
        self.assertEqual(self.request("GET", f"/api/sessions/{uuid4()}")[0], 404)
        self.assertEqual(self.request("GET", "/api/unknown")[0], 404)


class MemorySocket:
    """Only the stream interface BaseHTTPRequestHandler needs; not a TCP socket."""
    def __init__(self, request):
        self.source = io.BytesIO(request)
        self.output = io.BytesIO()

    def makefile(self, mode, buffering=-1):
        return self.source

    def sendall(self, data):
        self.output.write(data)


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(str(Path(self.temp.name) / "sessions.sqlite3"))
        self.service = TutorService(self.store, NoNetworkModel())

    def request(self, method, path, body=None, headers=None):
        headers = {"Host": "127.0.0.1:8000", "Content-Type": "application/json", **(headers or {})}
        payload = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Length"] = str(len(payload))
        raw = (f"{method} {path} HTTP/1.0\r\n" + "\r\n".join(f"{key}: {value}" for key, value in headers.items()) + "\r\n\r\n").encode() + payload
        sock = MemorySocket(raw)
        Handler(sock, ("127.0.0.1", 12345), object(), service=self.service, slots=threading.BoundedSemaphore(8))
        head, body = sock.output.getvalue().split(b"\r\n\r\n", 1)
        return int(head.split()[1]), json.loads(body)

    def test_health_does_not_use_provider(self):
        self.assertEqual(self.request("GET", "/api/health"), (200, {"status": "ok"}))

    def test_complete_session_api_without_sockets(self):
        status, session = self.request("POST", "/api/sessions", {"scenario_id": "limit-radical"})
        self.assertEqual(status, 201)
        status, current = self.request("POST", f"/api/sessions/{session['id']}/messages", {
            "text": "Дай ответ", "request_id": str(uuid4()), "expected_version": 0})
        self.assertEqual(status, 200)
        self.assertEqual(current["version"], 1)
        self.assertEqual(self.request("GET", f"/api/sessions/{session['id']}")[1], current)

    def test_foreign_origin_and_host(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/sessions", {}, {"Origin": "https://evil.example"})[0], 403)

    def test_validation_and_missing_routes(self):
        self.assertEqual(self.request("POST", "/api/sessions", {"scenario_id": 8})[0], 400)
        self.assertEqual(self.request("POST", "/api/sessions", {"unknown": "x"})[0], 400)
        self.assertEqual(self.request("GET", "/api/unknown")[0], 404)
        self.assertEqual(self.request("GET", "/api/sessions/not-a-uuid")[0], 404)

    def test_private_file_cannot_be_served(self):
        self.assertEqual(self.request("GET", "/../../.env")[0], 404)
        self.assertEqual(self.request("GET", "/%2e%2e/%2e%2e/.env")[0], 404)

    def test_plaintext_post_is_rejected(self):
        self.assertEqual(self.request("POST", "/api/sessions", {}, {"Content-Type": "text/plain"})[0], 415)

    def test_preview_proxy_origin_matches_host(self):
        self.assertEqual(self.request("GET", "/api/health", headers={"Host": "terminal.local:4173", "Origin": "http://terminal.local:4173"})[0], 200)


if __name__ == "__main__":
    unittest.main()
