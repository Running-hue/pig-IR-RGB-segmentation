"""Serve the real page after relocating its JavaScript and stylesheet files."""
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from backend.app import WorkbenchHTTPServer, make_handler
from backend.workspace import Workspace


class PageAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and attrs.get('src'):
            self.urls.append((attrs['src'], 'javascript'))
        if tag == 'link' and attrs.get('rel') == 'stylesheet':
            self.urls.append((attrs['href'], 'text/css'))


class StaticAssetsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='workbench-static-')
        workspace = Workspace(Path(cls.temp.name) / 'state')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(workspace, 'asset-test-token'))
        cls.address = f'http://127.0.0.1:{cls.server.server_port}'
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join(timeout=5)
        cls.temp.cleanup()

    def test_page_references_load_with_correct_types(self):
        with urlopen(self.address, timeout=5) as response:
            page = response.read().decode('utf-8')
            self.assertIn('text/html', response.headers['Content-Type'])
        self.assertIn('asset-test-token', page)
        self.assertNotIn('__TOKEN__', page)
        self.assertIn('window-sessions-v1', page)
        self.assertNotIn('__WORKSPACE_PROTOCOL__', page)
        parser = PageAssets()
        parser.feed(page)
        self.assertEqual(len(parser.urls), 3)
        for url, mime in parser.urls:
            with self.subTest(url=url), urlopen(self.address + url, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(mime, response.headers['Content-Type'])
                self.assertTrue(response.read())

    def test_unlisted_files_and_traversal_remain_inaccessible(self):
        for path in ['/backend/app.py', '/js/../../backend/workspace.py', '/css/missing.css']:
            with self.subTest(path=path), self.assertRaises(HTTPError) as caught:
                urlopen(self.address + path, timeout=5)
            self.assertEqual(caught.exception.code, 404)

    def test_running_process_advertises_window_session_protocol(self):
        import json
        with urlopen(self.address + '/api/status', timeout=5) as response:
            self.assertEqual(json.load(response), {'workspace_protocol': 'window-sessions-v1'})

    def test_workbench_cannot_start_on_an_already_listening_port(self):
        with self.assertRaises(OSError):
            WorkbenchHTTPServer(self.server.server_address, self.server.RequestHandlerClass)

    def test_exclusive_workbench_blocks_a_second_standard_http_server(self):
        with WorkbenchHTTPServer(('127.0.0.1', 0), self.server.RequestHandlerClass) as server:
            with self.assertRaises(OSError):
                ThreadingHTTPServer(server.server_address, self.server.RequestHandlerClass)


if __name__ == '__main__':
    unittest.main()
