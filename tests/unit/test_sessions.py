"""HTTP and worker regression for independent windows on one server."""
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.app import make_handler
from backend.core import Image, np, atomic_json, discover, write_draft
from backend.sessions import WorkspaceSessions
from backend.workspace import Workspace


class WindowSessionsTests(unittest.TestCase):
    FIRST = 'window-first-0123456789'
    SECOND = 'window-second-0123456789'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'raw'
        folder = self.source / 'pig_7' / 'capture_1'
        folder.mkdir(parents=True)
        y, x = np.indices((120, 160))
        ir = np.where(((x-90)/55)**2+((y-58)/27)**2 < 1, 1000, 20).astype(np.uint16)
        np.save(folder / 'infrared.npy', ir)
        np.save(folder / 'depth_mm.npy', np.full(ir.shape, 900, np.uint16))
        Image.fromarray(ir).save(folder / 'infrared.png')
        self.parent = self.root / 'results'
        self.parent.mkdir()
        self.outputs = []
        for name in ('first', 'second'):
            output = self.parent / name
            output.mkdir()
            rows = discover(self.source)
            atomic_json(output / 'dataset.json', {'source': str(self.source), 'frames': rows})
            write_draft(rows[0], output)
            self.outputs.append(output)
        self.default = Workspace(self.root / 'state', model_factory=object,
                                 processor=lambda row, out, model: write_draft(row, out))
        self.handler = make_handler(self.default, 'test-token')
        self.sessions = self.handler.workspace_sessions
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), self.handler)
        self.address = f'http://127.0.0.1:{self.server.server_port}'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.ready = patch('backend.sam_backend.ready', return_value=True)
        self.ready.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.sessions.close()
        self.ready.stop()
        self.temp.cleanup()

    def request(self, path, session=None, payload=None):
        headers = {}
        if session is not None:
            headers['X-Workspace-Id'] = session
        if payload is not None:
            headers.update({'Content-Type': 'application/json', 'X-App-Token': 'test-token'})
        request = Request(self.address + path, headers=headers,
                          data=None if payload is None else json.dumps(payload).encode())
        with urlopen(request, timeout=5) as response:
            body = response.read()
            return json.loads(body) if response.headers['Content-Type'].startswith('application/json') else body

    def open(self, session, index):
        return self.request('/api/open_results', session, {'output': str(self.outputs[index])})

    def test_new_window_is_empty_and_switch_does_not_change_other_window(self):
        first = self.open(self.FIRST, 0)
        self.assertIsNone(self.request('/api/captures', self.SECOND)['output'])
        second = self.open(self.SECOND, 1)
        self.assertNotEqual(first['dataset_id'], second['dataset_id'])
        self.assertEqual(self.request('/api/captures', self.FIRST)['dataset_id'], first['dataset_id'])
        self.open(self.SECOND, 0)
        self.assertEqual(self.request('/api/captures', self.FIRST)['dataset_id'], first['dataset_id'])
        self.assertIsNone(self.request('/api/captures')['output'])

    def test_frame_image_csv_and_save_are_routed_to_the_window(self):
        first, second = self.open(self.FIRST, 0), self.open(self.SECOND, 1)
        row = first['frames'][0]
        self.request('/api/decide', self.FIRST, {
            'dataset_id': first['dataset_id'], 'id': row['id'], 'revision': 0,
            'decision': 'keep', 'notes': 'only-first-window'})
        for session, data, expected in ((self.FIRST, first, True), (self.SECOND, second, False)):
            query = f"?workspace_id={session}&dataset_id={data['dataset_id']}"
            csv = self.request('/api/review.csv' + query).decode('utf-8-sig')
            self.assertEqual('only-first-window' in csv, expected)
            image = self.request('/api/image' + query + f"&id={row['id']}&kind=base")
            self.assertTrue(image.startswith(b'\x89PNG'))
        with self.assertRaises(HTTPError) as caught:
            self.request(f"/api/frame?id={row['id']}&dataset_id={first['dataset_id']}", self.SECOND)
        self.assertEqual(caught.exception.code, 400)

    def test_failed_open_in_other_window_does_not_interrupt_running_batch(self):
        first = self.sessions.get(self.FIRST)
        entered, release = threading.Event(), threading.Event()
        def process(row, output, model):
            entered.set()
            if not release.wait(timeout=10):
                raise RuntimeError('Test did not release capture')
            write_draft(row, output)
        first.processor = process
        first.start({'source': str(self.source), 'parent': str(self.parent), 'name': 'active-batch'})
        try:
            self.assertTrue(entered.wait(timeout=5))
            second = self.open(self.SECOND, 1)
            job_id, worker = first.job['id'], first.worker
            progress = first.dataset.output / 'batch_job.json'
            before = (progress.read_bytes(), progress.stat().st_mtime_ns)
            invalid = self.parent / 'invalid-results'
            invalid.mkdir()
            (invalid / 'dataset.json').write_text('{broken json', encoding='utf-8')
            for output in (self.parent / 'missing', self.source, invalid):
                with self.subTest(output=str(output)), self.assertRaises(HTTPError) as caught:
                    self.request('/api/open_results', self.SECOND, {'output': str(output)})
                self.assertEqual(caught.exception.code, 400)
                job = self.request('/api/job', self.FIRST)['job']
                self.assertEqual((job['id'], job['status'], job['done']), (job_id, 'running', 0))
                self.assertIs(first.worker, worker)
                self.assertTrue(worker.is_alive())
                self.assertFalse(first.stop_event.is_set())
                self.assertEqual((progress.read_bytes(), progress.stat().st_mtime_ns), before)
                self.assertEqual(self.request('/api/captures', self.SECOND)['dataset_id'], second['dataset_id'])
        finally:
            release.set()
            first.worker.join(timeout=10)
        self.assertEqual(first.job['status'], 'completed')
        self.assertEqual(first.job['success'], 1)

    def test_refresh_and_restart_restore_only_the_same_session(self):
        self.open(self.FIRST, 0)
        self.open(self.SECOND, 1)
        registry = WorkspaceSessions(Workspace(self.root / 'state'))
        try:
            self.assertEqual(registry.get(self.FIRST).listing()['output'], str(self.outputs[0]))
            self.assertEqual(registry.get(self.SECOND).listing()['output'], str(self.outputs[1]))
            self.assertIsNone(registry.get('window-third-0123456789').listing()['output'])
        finally:
            registry.close()

    def test_legacy_output_migrates_once_and_model_is_shared(self):
        self.default.open_results(str(self.outputs[0]))
        first = self.sessions.get(self.FIRST)
        second = self.sessions.get(self.SECOND)
        self.assertEqual(first.listing()['output'], str(self.outputs[0]))
        self.assertIsNone(second.listing()['output'])
        self.assertIs(first.get_model(), second.get_model())
        self.assertIs(first.inference_lock, second.inference_lock)
        self.assertIsNot(first.lock, second.lock)
        self.assertIsNot(first.stop_event, second.stop_event)

    def test_running_or_paused_job_does_not_block_other_window(self):
        first, second = self.sessions.get(self.FIRST), self.sessions.get(self.SECOND)
        payload = {'source': str(self.source), 'parent': str(self.parent), 'name': 'batch-first'}
        # Queue both jobs behind the shared model to test pause while waiting.
        with first.inference_lock:
            first.start(payload)
            first.pause()
            second.start({**payload, 'name': 'batch-second'})
        second.worker.join(timeout=10)
        self.assertFalse(second.worker.is_alive())
        with first.job_condition:
            self.assertTrue(first.job_condition.wait_for(lambda: first.job['status'] == 'paused', timeout=5))
        self.assertEqual(self.request('/api/job', self.FIRST)['job']['status'], 'paused')
        self.assertEqual(self.request('/api/job', self.SECOND)['job']['status'], 'completed')
        with self.assertRaises(HTTPError) as caught:
            self.request('/api/batch/stop', self.SECOND, {'job_id': first.job['id']})
        self.assertEqual(caught.exception.code, 400)
        self.request('/api/batch/stop', self.FIRST, {'job_id': first.job['id']})
        first.worker.join(timeout=5)
        self.assertEqual(first.job['done'], 0)
        self.assertEqual(second.job['done'], 1)

    def test_explicit_startup_output_still_opens_with_existing_session_history(self):
        self.open(self.FIRST, 0)
        registry = WorkspaceSessions(self.default, initial_output=self.outputs[1])
        try:
            self.assertEqual(registry.get(self.SECOND).listing()['output'], str(self.outputs[1]))
            self.assertEqual(registry.get(self.FIRST).listing()['output'], str(self.outputs[0]))
            self.assertIsNone(registry.get('window-third-0123456789').listing()['output'])
        finally:
            registry.close()

    def test_export_status_belongs_only_to_the_requesting_window(self):
        first = self.open(self.FIRST, 0)
        self.open(self.SECOND, 1)
        self.request('/api/export', self.FIRST, {
            'dataset_id': first['dataset_id'], 'parent': str(self.parent),
            'name': 'export-first', 'scope': 'all'})
        self.sessions.get(self.FIRST).export_worker.join(timeout=10)
        self.assertEqual(self.request('/api/job', self.FIRST)['export_job']['status'], 'completed')
        self.assertIsNone(self.request('/api/job', self.SECOND)['export_job'])
        self.assertTrue((self.parent / 'export-first' / 'dataset.json').is_file())

    def test_simultaneous_batches_cannot_overwrite_the_same_output(self):
        from concurrent.futures import ThreadPoolExecutor
        first, second = self.sessions.get(self.FIRST), self.sessions.get(self.SECOND)
        barrier = threading.Barrier(2)

        def start(workspace):
            barrier.wait(timeout=5)
            try:
                workspace.start({'source': str(self.source), 'parent': str(self.parent), 'name': 'same-name'})
                return 'started'
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start, (first, second)))
        self.assertEqual(results.count('started'), 1)
        self.assertTrue(any('已有文件' in result for result in results))

    def test_session_id_cannot_escape_state_directory(self):
        for session in ('../../outside-directory', '', 'x' * 81):
            with self.subTest(session=session), self.assertRaises(HTTPError) as caught:
                self.request('/api/captures', session)
            self.assertEqual(caught.exception.code, 400)


if __name__ == '__main__':
    unittest.main()
