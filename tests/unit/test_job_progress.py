"""Sync-client locks must not interrupt a batch or discard its latest state."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.core import atomic_json
from backend.job_progress import CHECKPOINT_DIRECTORY, checkpoint_paths, load_job, save_job


class JobProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def locked_primary(self, path, value, **options):
        if Path(path).name == 'batch_job.json':
            raise PermissionError('sync client holds file')
        return atomic_json(path, value, **options)

    def test_latest_checkpoint_survives_a_locked_primary_and_restart(self):
        save_job(self.root, {'id': 'first', 'status': 'running', 'done': 1})
        original = (self.root / 'batch_job.json').read_bytes()
        with patch('backend.job_progress.atomic_json', side_effect=self.locked_primary):
            for done in range(2, 10):
                save_job(self.root, {'id': 'first', 'status': 'running', 'done': done})
            save_job(self.root, {'id': 'retry', 'status': 'completed', 'done': 10})
        self.assertEqual((self.root / 'batch_job.json').read_bytes(), original)
        self.assertEqual(load_job(self.root), {'id': 'retry', 'status': 'completed', 'done': 10})
        self.assertEqual(len(checkpoint_paths(self.root)), 2)
        save_job(self.root, {'id': 'retry', 'status': 'completed', 'done': 11})
        self.assertEqual(load_job(self.root)['done'], 11)
        self.assertEqual(checkpoint_paths(self.root), [])

    def test_cannot_cleanup_locked_checkpoints_but_can_save_next_state(self):
        with patch('backend.job_progress.atomic_json', side_effect=self.locked_primary), \
                patch.object(Path, 'unlink', side_effect=PermissionError('sync lock')):
            for done in range(5):
                save_job(self.root, {'status': 'running', 'done': done})
        self.assertEqual(load_job(self.root)['done'], 4)

    def test_incomplete_checkpoint_does_not_hide_valid_previous_state(self):
        with patch('backend.job_progress.atomic_json', side_effect=self.locked_primary):
            save_job(self.root, {'status': 'paused', 'done': 3})
        (self.root / CHECKPOINT_DIRECTORY / '99999999999999999999-broken.json').write_text('{')
        self.assertEqual(load_job(self.root), {'status': 'paused', 'done': 3})

    def test_failed_fallback_propagates_and_keeps_previous_progress(self):
        save_job(self.root, {'status': 'running', 'done': 2})
        with patch('backend.job_progress.atomic_json', side_effect=PermissionError('all writes denied')):
            with self.assertRaises(PermissionError):
                save_job(self.root, {'status': 'running', 'done': 3})
        self.assertEqual(load_job(self.root)['done'], 2)

    def test_unrelated_io_error_is_not_hidden(self):
        with patch('backend.job_progress.atomic_json', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                save_job(self.root, {'done': 1})
        self.assertFalse((self.root / CHECKPOINT_DIRECTORY).exists())

    def test_legacy_primary_and_missing_progress(self):
        self.assertIsNone(load_job(self.root))
        atomic_json(self.root / 'batch_job.json', {'status': 'completed', 'done': 3})
        self.assertEqual(load_job(self.root), {'status': 'completed', 'done': 3})

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_real_windows_reader_without_delete_sharing_uses_checkpoint(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        save_job(self.root, {'status': 'running', 'done': 1})
        primary = self.root / 'batch_job.json'
        original = primary.read_bytes()
        handle = kernel.CreateFileW(str(primary), 0x80000000, 3, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            save_job(self.root, {'status': 'completed', 'done': 2})
            self.assertEqual(primary.read_bytes(), original)
            self.assertEqual(load_job(self.root), {'status': 'completed', 'done': 2})
        finally:
            kernel.CloseHandle(handle)
        save_job(self.root, {'status': 'completed', 'done': 2})
        self.assertEqual(json.loads(primary.read_text())['done'], 2)
        self.assertEqual(checkpoint_paths(self.root), [])
