"""Exercise resource extraction through real HTTP, using an empty workspace."""
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from backend.app import APP_DIR, ThreadingHTTPServer, make_handler
from backend.sam_backend import MODEL_DIR
from backend.workspace import Workspace


class StaticResourceTests(unittest.TestCase):
    def test_page_assets_token_and_private_files(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(APP_DIR, root)
        self.assertEqual(MODEL_DIR, root / '.models')
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Workspace(Path(temporary) / 'state')
            server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(workspace, 'resource-test-token'))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                with urlopen(base + '/', timeout=5) as response:
                    page = response.read().decode('utf-8')
                self.assertIn('content="resource-test-token"', page)
                self.assertNotIn('__TOKEN__', page)
                self.assertLess(page.index('/editor.js'), page.index('/workflow.js'))
                for route, relative, mime in [
                    ('/editor.js', 'js/editor.js', 'text/javascript'),
                    ('/workflow.js', 'js/workflow.js', 'text/javascript'),
                    ('/styles.css', 'css/styles.css', 'text/css'),
                ]:
                    with self.subTest(route=route), urlopen(base + route + '?v=test', timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), mime)
                        self.assertEqual(response.read(), (root / 'frontend' / relative).read_bytes())
                for route in ['/backend/app.py', '/.state/settings.json', '/config/model_manifest.json',
                              '/../app.py', '/frontend/../backend/core.py']:
                    with self.subTest(route=route), self.assertRaises(HTTPError) as error:
                        urlopen(base + route, timeout=5)
                    self.assertEqual(error.exception.code, 404)
                self.assertFalse(workspace.settings_file.exists())
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
