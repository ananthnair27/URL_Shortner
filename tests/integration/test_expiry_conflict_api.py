import json
import unittest
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from shortener.config import Settings
from shortener.server import create_server
from shortener.storage import LinkRepository


class ExpiryAndConflictApiTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 3, 1, tzinfo=timezone.utc)
        db_dir = self.enterContext(TemporaryDirectory())
        db_path = str(Path(db_dir) / "links.db")
        repo = LinkRepository(db_path)
        try:
            repo.insert_link("legacy", "https://a.example", self.now)
        finally:
            repo.close()
        self.srv = create_server(Settings(host="127.0.0.1", port=0, db_path=db_path),
                                 clock=lambda: self.now)
        self.addCleanup(self.srv.server_close)
        thread = Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, payload=None):
        conn = HTTPConnection(*self.srv.server_address, timeout=5)
        try:
            if payload is None:
                conn.request(method, path)
            else:
                conn.request(method, path, json.dumps(payload), {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                raw = response.read()
                body = json.loads(raw) if raw and response.headers.get_content_type() == "application/json" else None
                return response.status, response.headers, body
        finally:
            conn.close()

    def test_duplicate_alias_returns_409(self):
        self.assertEqual(self.call("POST", "/api/v1/links", {"url": "https://a.example", "alias": "taken"})[0], 201)
        status, _, body = self.call("POST", "/api/v1/links", {"url": "https://b.example", "alias": "taken"})
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "alias_conflict")

    def test_expired_link_returns_410(self):
        status, _, body = self.call("POST", "/api/v1/links", {
            "url": "https://a.example", "expires_at": "2026-03-01T01:02:00+01:00",
        })
        self.assertEqual(status, 201)
        self.assertIsNotNone(body["expires_at"])
        code = body["code"]
        deadline = self.now + timedelta(minutes=2)
        for delta, expired in ((-1, False), (0, True), (1, True)):
            with self.subTest(microseconds_from_deadline=delta):
                self.now = deadline + timedelta(microseconds=delta)
                status, headers, body = self.call("GET", "/" + code)
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                if expired:
                    self.assertEqual(status, 410)
                    self.assertIsNone(headers.get("Location"))
                    self.assertEqual(body["error"]["code"], "link_expired")
                else:
                    self.assertEqual(status, 302)
                    self.assertEqual(headers.get("Location"), "https://a.example")
                status, headers, body = self.call("GET", "/api/v1/links/" + code)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assertEqual(body["expires_at"], "2026-03-01T00:02:00Z")
                self.assertIs(body["expired"], expired)

    def test_invalid_expiration_returns_400(self):
        for alias, value in (("invalid", None), ("past", "2026-02-28T23:59:59.999Z"),
                             ("equal", "2026-03-01T00:00:00Z")):
            with self.subTest(expires_at=value):
                status, _, _ = self.call("POST", "/api/v1/links", {
                    "url": "https://a.example", "alias": alias, "expires_at": value,
                })
                self.assertEqual(status, 400)
                self.assertEqual(self.call("GET", "/api/v1/links/" + alias)[0], 404)

    def test_links_without_expiration_keep_working(self):
        status, _, body = self.call("POST", "/api/v1/links", {"url": "https://a.example"})
        self.assertEqual(status, 201)
        for code in ("legacy", body["code"]):
            with self.subTest(code=code):
                status, headers, _ = self.call("GET", "/" + code)
                self.assertEqual(status, 302)
                self.assertEqual(headers.get("Location"), "https://a.example")
                status, _, body = self.call("GET", "/api/v1/links/" + code)
                self.assertEqual(status, 200)
                self.assertIsNone(body["expires_at"])
                self.assertIs(body["expired"], False)

    def test_unknown_link_is_not_found(self):
        for path in ("/missing", "/api/v1/links/missing"):
            with self.subTest(path=path):
                self.assertEqual(self.call("GET", path)[0], 404)


if __name__ == "__main__":
    unittest.main()
