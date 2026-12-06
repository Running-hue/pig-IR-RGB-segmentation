"""Atomic writes survive temporary Windows replacement locks without clobbering."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.core import atomic_bytes


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.target=self.root/'progress.json'
        self.target.write_bytes(b'old')

    def test_temporary_replacement_lock_is_retried(self):
        import os
        replace=os.replace
        calls=[]
        def locked(source,target):
            calls.append(source)
            if len(calls)<3:raise PermissionError('temporarily locked')
            replace(source,target)
        with patch('backend.core.os.replace',side_effect=locked),patch('backend.core.time.sleep') as sleep:
            atomic_bytes(self.target,b'new')
        self.assertEqual(self.target.read_bytes(),b'new')
        self.assertEqual(len(calls),3)
        self.assertEqual(sleep.call_count,2)
        self.assertEqual(list(self.root.iterdir()),[self.target])

    def test_permanent_lock_preserves_previous_file_and_cleans_temp(self):
        with patch('backend.core.os.replace',side_effect=PermissionError('locked')), \
                patch('backend.core.time.sleep') as sleep:
            with self.assertRaises(PermissionError):atomic_bytes(self.target,b'new')
        self.assertEqual(self.target.read_bytes(),b'old')
        self.assertEqual(sleep.call_count,7)
        self.assertEqual(list(self.root.iterdir()),[self.target])

    def test_concurrent_writers_use_distinct_temporary_files(self):
        import os
        replace=os.replace
        barrier=threading.Barrier(2)
        temporary=[]
        seen_lock=threading.Lock()
        def concurrent(source,target):
            with seen_lock:
                first_attempt=source not in temporary
                if first_attempt:temporary.append(source)
            if first_attempt:barrier.wait(timeout=5)
            replace(source,target)
        with patch('backend.core.os.replace',side_effect=concurrent),ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda data:atomic_bytes(self.target,data),[b'A'*20000,b'B'*20000]))
        self.assertEqual(len(set(temporary)),2)
        self.assertIn(self.target.read_bytes(),[b'A'*20000,b'B'*20000])
        self.assertEqual(list(self.root.iterdir()),[self.target])

    def test_other_io_errors_are_not_retried(self):
        with patch('backend.core.os.replace',side_effect=FileNotFoundError('missing')), \
                patch('backend.core.time.sleep') as sleep:
            with self.assertRaises(FileNotFoundError):atomic_bytes(self.target,b'new')
        sleep.assert_not_called()
        self.assertEqual(self.target.read_bytes(),b'old')
