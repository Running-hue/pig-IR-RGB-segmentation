"""Do not mistake opening the old server for restarting the updated backend."""
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from scripts.launch_workbench import inspect_service, main


class LauncherTests(unittest.TestCase):
    def test_connection_refused_starts_new_backend(self):
        with patch('scripts.launch_workbench.read_json', side_effect=URLError(ConnectionRefusedError())), \
                patch('backend.app.main') as start:
            self.assertEqual(main(['--port', '8799', '--open']), 0)
        start.assert_called_once_with(['--port', '8799', '--open'])

    def test_existing_compatible_service_is_opened_without_restart(self):
        with patch('scripts.launch_workbench.read_json', return_value={'workspace_protocol': 'window-sessions-v1'}), \
                patch('scripts.launch_workbench.webbrowser.open') as browser, \
                patch('backend.app.main') as start, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['--open']), 0)
        browser.assert_called_once_with('http://127.0.0.1:8768')
        start.assert_not_called()
        self.assertIn('未重启服务', output.getvalue())

    def test_old_backend_with_running_task_reports_restart_required(self):
        missing = HTTPError('http://127.0.0.1:8768/api/status', 404, 'missing', {}, io.BytesIO())
        listing = {'frames': [], 'job': {'status': 'running', 'done': 16, 'total': 1244}}
        with patch('scripts.launch_workbench.read_json', side_effect=[missing, listing]), \
                patch('scripts.launch_workbench.webbrowser.open') as browser, \
                patch('backend.app.main') as start, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['--open']), 2)
        browser.assert_called_once()
        start.assert_not_called()
        self.assertIn('旧版工作台仍占用端口 8768', output.getvalue())
        self.assertIn('16 / 1244', output.getvalue())
        self.assertIn('任务继续保留', output.getvalue())

    def test_timeout_does_not_try_to_launch_over_existing_process(self):
        with patch('scripts.launch_workbench.read_json', side_effect=URLError(TimeoutError())), \
                patch('backend.app.main') as start, redirect_stdout(io.StringIO()):
            self.assertEqual(main([]), 2)
        start.assert_not_called()

    def test_unknown_service_is_rejected(self):
        with patch('scripts.launch_workbench.read_json', side_effect=[{}, {'unrelated': True}]):
            with self.assertRaisesRegex(ValueError, '其他服务占用'):
                inspect_service('http://127.0.0.1:8768')


if __name__ == '__main__':
    unittest.main()
