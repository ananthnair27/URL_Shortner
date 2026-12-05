import json
import unittest
from datetime import datetime, timezone
from http.server import HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from shortener.api import Api, make_handler
from shortener.config import Settings
from shortener.errors import ValidationError
from shortener.link_list_response import serialize_link_list
from shortener.service import LinkService
from shortener.storage import LinkRepository


LINKS_PATH = '/api/v1/links'


class FixtureListService(LinkService):
    """Supply a test-only collection policy without changing production authorization."""

    def authorize_list_links(self, headers):
        return '?vis' if headers.get('X-Test-Principal') == 'pagination-reader' else None

    def list_links(self, scope, *, limit, offset):
        rows = self.repo._conn.execute(
            'SELECT code, target_url, created_at FROM links WHERE code GLOB ? '
            'ORDER BY created_at DESC, code COLLATE BINARY ASC LIMIT ? OFFSET ?',
            (scope, limit, offset),
        )
        return serialize_link_list(
            (code, url, datetime.fromisoformat(created_at)) for code, url, created_at in rows
        )['items']


class LinkListPaginationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(TemporaryDirectory())
        repo = LinkRepository(str(Path(directory) / 'links.sqlite'))
        cls.addClassCleanup(repo._conn.close)
        settings = Settings()
        service = FixtureListService(
            repo, settings, clock=lambda: datetime(2026, 3, 1, tzinfo=timezone.utc)
        )
        for index, code in enumerate(('avis', 'Cout', 'Bvis', 'Avis')):
            service.create_link(f'https://example.com/pagination/{index}', code)

        server = cls.enterClassContext(HTTPServer(('127.0.0.1', 0), make_handler(Api(service, settings))))
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        cls.url = f'http://127.0.0.1:{server.server_port}{LINKS_PATH}'

    def get(self, query='', *, authorized=True):
        headers = {'X-Test-Principal': 'pagination-reader'} if authorized else {}
        request = Request(self.url + ('?' + query if query else ''), headers=headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, response.headers, json.load(response)

    def test_list_rejects_invalid_raw_pagination(self):
        queries = (
            'limit=', 'offset=', 'limit', 'offset', 'limit=1&limit=1', 'offset=0&offset=1',
            'limit=-1', 'offset=-1', 'limit=1.5', 'offset=0.5', 'limit=abc', 'offset=abc',
            'limit=%2B1', 'offset=+1', 'limit=%D9%A1', 'offset=%EF%BC%91', 'limit=0',
            'limit=101', 'offset=2147483648', 'limit=' + '9' * 5000, 'offset=' + '9' * 5000,
        )
        for query in queries:
            with self.subTest(query=query[:40]):
                status, headers, body = self.get(query)
                self.assertEqual(status, 400, body)
                self.assertEqual(headers.get_content_type(), 'application/json')
                self.assertIsInstance(body, dict)
                self.assertIsInstance(body.get('error'), dict)
                self.assertEqual(body['error'].get('code'), ValidationError('').error_code)
                self.assertIsInstance(body['error'].get('message'), str)
                self.assertTrue(body['error']['message'])

    def test_list_accepts_raw_decimal_pagination(self):
        status, headers, body = self.get()
        self.assertEqual(status, 200, body)
        self.assertEqual(headers.get_content_type(), 'application/json')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        items = body['items']
        self.assertEqual(items, [
            {'code': code, 'targetUrl': f'https://example.com/pagination/{index}',
             'createdAt': '2026-03-01T00:00:00Z'}
            for code, index in (('Avis', 3), ('Bvis', 2), ('avis', 0))
        ])

        for query, start, stop in (
            ('limit=%32&offset=%31', 1, 3),
            ('limit=0002&offset=0001', 1, 3),
            ('limit=%30%30%31&offset=%30%30%31', 1, 2),
            ('limit=1&offset=0', 0, 1),
            ('limit=100&offset=0', 0, 3),
            ('limit=2&offset=2', 2, 4),
            ('offset=3', 3, None),
            ('limit=100&offset=2147483647', 2147483647, None),
        ):
            with self.subTest(query=query):
                status, headers, body = self.get(query)
                self.assertEqual(status, 200, body)
                self.assertEqual(headers.get_content_type(), 'application/json')
                self.assertEqual(headers['Cache-Control'], 'no-store')
                self.assertEqual(body['items'], items[start:stop])

    def test_scope_is_required_before_pagination_validation(self):
        for query in ('', 'limit='):
            with self.subTest(query=query):
                status, _, body = self.get(query, authorized=False)
                self.assertEqual(status, 403, body)
                self.assertEqual(body['error']['code'], 'forbidden')
