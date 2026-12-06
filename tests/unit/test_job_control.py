"""Deterministic worker-boundary tests; no SAM model or user data required."""
import json
from pathlib import Path
from queue import Queue
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.core import Image, np, write_draft
from backend.workspace import Workspace


class JobControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/'source'
        self.parent=self.root/'results';self.parent.mkdir()
        for i in range(3):
            folder=self.source/'pig_7'/f'capture_{i}';folder.mkdir(parents=True)
            y,x=np.indices((120,160));pig=((x-90)/55)**2+((y-58)/27)**2<1
            ir=np.where(pig,1000,20).astype(np.uint16)
            np.save(folder/'infrared.npy',ir)
            np.save(folder/'depth_mm.npy',np.where(pig,900,2200).astype(np.uint16))
            Image.fromarray(ir).save(folder/'infrared.png')
        self.entered=Queue();self.release=threading.Semaphore(0);self.calls=[]
        def process(row,out,model):
            self.calls.append(row['id']);self.entered.put(row['id'])
            if not self.release.acquire(timeout=10):
                raise RuntimeError('Test did not release the capture')
            write_draft(row,out)
        self.manager=Workspace(self.root/'state',model_factory=object,processor=process)
        self.ready=patch('backend.sam_backend.ready',return_value=True)
        self.ready.start();self.addCleanup(self.ready.stop)

    def tearDown(self):
        self.manager.stop()
        for _ in range(3):self.release.release()
        if self.manager.worker:
            self.manager.worker.join(timeout=10)
            self.assertFalse(self.manager.worker.is_alive(),'Stopped worker must wake from pause')

    def start(self,**payload):
        return self.manager.start({'source':str(self.source),'parent':str(self.parent),'name':'run','automatic':False,**payload})

    def pause_at_boundary(self):
        self.assertEqual(self.manager.pause()['status'],'pausing')
        self.release.release()
        with self.manager.job_condition:
            self.assertTrue(self.manager.job_condition.wait_for(lambda:self.manager.job['status']=='paused',timeout=5))
        self.assertTrue(self.entered.empty(),'No new capture may start while paused')

    def test_multiple_pauses_resume_remaining_captures_without_repeating(self):
        self.start();self.entered.get(timeout=5);job_id=self.manager.job['id']
        self.pause_at_boundary()
        self.assertEqual(self.manager.job['done'],1)
        first_pause=self.manager.pause_started
        with patch('backend.workspace.time.monotonic',return_value=first_pause+12):
            self.assertEqual(self.manager.resume()['paused_seconds'],12)
        self.entered.get(timeout=5)
        self.pause_at_boundary()
        second_pause=self.manager.pause_started
        with patch('backend.workspace.time.monotonic',return_value=second_pause+18):
            self.assertEqual(self.manager.resume()['paused_seconds'],30)
        self.entered.get(timeout=5);self.release.release()
        self.manager.worker.join(timeout=5)
        self.assertEqual(self.manager.job['status'],'completed')
        self.assertEqual(self.manager.job['done'],3)
        self.assertEqual(self.manager.job['id'],job_id)
        self.assertEqual(len(set(self.calls)),3)
        self.assertNotIn('paused_at',self.manager.job)
        with self.assertRaises(ValueError):self.manager.resume()

    def test_stop_paused_wakes_worker_and_preserves_finished_results(self):
        self.start();self.entered.get(timeout=5);self.pause_at_boundary()
        with self.assertRaisesRegex(ValueError,'正在运行'):self.manager._idle()
        with self.assertRaisesRegex(ValueError,'正在运行'):self.start(name='blocked')
        self.assertEqual(self.manager.stop()['status'],'stopping')
        self.manager.worker.join(timeout=5)
        self.assertEqual(self.manager.job['status'],'stopped')
        self.assertEqual(self.manager.job['done'],1)
        self.assertEqual(len(self.calls),1)
        self.assertTrue((self.manager.dataset.output/self.manager.dataset.rows[0]['relative_dir']/'trunk_mask_draft.png').is_file())
        saved=json.loads((self.manager.dataset.output/'batch_job.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['status'],'stopped')
        self.assertNotIn('paused_at',saved)
        for method in [self.manager.resume,self.manager.pause]:
            with self.assertRaises(ValueError):method()

    def test_pause_during_last_capture_finishes_normally(self):
        self.start()
        for _ in range(2):
            self.entered.get(timeout=5);self.release.release()
        self.entered.get(timeout=5)
        self.manager.pause();self.release.release();self.manager.worker.join(timeout=5)
        self.assertEqual(self.manager.job['status'],'completed')
        self.assertEqual(self.manager.job['done'],3)

    def test_pause_while_loading_model_starts_no_capture_until_resume(self):
        loading=threading.Event();loaded=threading.Event()
        def model():
            loading.set();loaded.wait(timeout=5);return object()
        self.manager.model_factory=model
        try:
            self.start();self.assertTrue(loading.wait(timeout=5))
            self.manager.pause();loaded.set()
            with self.manager.job_condition:
                self.assertTrue(self.manager.job_condition.wait_for(lambda:self.manager.job['status']=='paused',timeout=5))
            self.assertEqual(self.calls,[])
            self.assertEqual(self.manager.job['done'],0)
            self.manager.resume();self.entered.get(timeout=5)
        finally:loaded.set()

    def test_reopening_saved_pause_reports_interruption(self):
        self.start();self.entered.get(timeout=5);self.pause_at_boundary()
        other=Workspace(self.root/'other-state',initial_output=self.manager.dataset.output)
        self.assertEqual(other.job['status'],'interrupted')
        with self.assertRaises(ValueError):other.resume()

    def test_resume_persist_error_does_not_leave_worker_asleep(self):
        self.start();self.entered.get(timeout=5);self.pause_at_boundary()
        with patch.object(self.manager,'_persist_job',side_effect=OSError('Test disk error')):
            with self.assertRaises(OSError):self.manager.resume()
        self.entered.get(timeout=5)
        self.assertEqual(self.manager.job['status'],'running')

    def test_controls_reject_missing_job(self):
        for method in [self.manager.pause,self.manager.resume]:
            with self.assertRaises(ValueError):method()

    def test_sync_client_progress_lock_does_not_stop_worker_or_lose_restart_state(self):
        from backend.core import atomic_json
        from backend.job_progress import load_job
        def locked_primary(path, value, **options):
            if Path(path).name=='batch_job.json':raise PermissionError('BaiduNetdisk sync lock')
            return atomic_json(path,value,**options)
        with patch('backend.job_progress.atomic_json',side_effect=locked_primary):
            self.start()
            for _ in range(3):self.entered.get(timeout=5);self.release.release()
            self.manager.worker.join(timeout=5)
        self.assertFalse(self.manager.worker.is_alive())
        self.assertEqual(self.manager.job['status'],'completed')
        output=self.manager.dataset.output
        self.assertEqual(load_job(output)['status'],'completed')
        other=Workspace(self.root/'other-state',initial_output=output)
        self.assertEqual(other.job['status'],'completed')
        self.assertEqual(other.job['success'],3)

    def test_progress_write_failure_exits_as_failed_and_retry_skips_saved_masks(self):
        persist=self.manager._persist_job
        def fail_progress():
            if self.manager.job['done']>=1:raise PermissionError('locked batch_job.json')
            persist()
        with patch.object(self.manager,'_persist_job',side_effect=fail_progress), \
                patch('backend.workspace.traceback.print_exc'):
            self.start(automatic=True)
            self.entered.get(timeout=5);self.release.release()
            self.manager.worker.join(timeout=5)
            self.assertFalse(self.manager.worker.is_alive())
            self.assertEqual(self.manager.job['status'],'failed')
        self.assertEqual(self.manager.job['done'],1)
        self.assertIn('locked batch_job.json',self.manager.job['error'])
        self.assertFalse((self.manager.dataset.output/'segmentation_failures.json').exists())
        self.assertEqual(self.manager.dataset.metadata(self.manager.dataset.rows[1])['status'],'pending')
        first=self.manager.dataset.output/self.manager.dataset.rows[0]['relative_dir']/'trunk_mask_draft.png'
        before=(first.read_bytes(),first.stat().st_mtime_ns)
        job_id=self.manager.job['id']
        restored=self.manager.retry_incomplete({'job_id':job_id,'dataset_id':self.manager.dataset.dataset_id})
        self.assertEqual(restored['job']['initial_done'],1)
        self.assertEqual(restored['job']['done'],1)
        self.assertEqual(restored['job']['screening']['unsure'],1)
        self.assertNotEqual(restored['job']['id'],job_id)
        self.assertEqual(restored['job']['previous_attempts'][0]['id'],job_id)
        for _ in range(2):self.entered.get(timeout=5);self.release.release()
        self.manager.worker.join(timeout=5)
        self.assertEqual(self.manager.job['status'],'completed')
        self.assertEqual(self.manager.job['success'],3)
        self.assertEqual(len(self.calls),3)
        self.assertEqual((first.read_bytes(),first.stat().st_mtime_ns),before)

    def test_failure_record_write_error_cannot_leave_running_status(self):
        def fail(row,out,model):raise RuntimeError('inference failed')
        self.manager.processor=fail
        with patch('backend.dataset.Dataset.record_failure',side_effect=PermissionError('failure report locked')), \
                patch('backend.workspace.traceback.print_exc'):
            self.start();self.manager.worker.join(timeout=5)
        self.assertFalse(self.manager.worker.is_alive())
        self.assertEqual(self.manager.job['status'],'failed')
        self.assertIn('failure report locked',self.manager.job['error'])
        self.assertIn('finished_at',self.manager.job)

    def test_model_and_failure_report_errors_still_leave_terminal_status(self):
        def fail():raise RuntimeError('model unavailable')
        self.manager.model_factory=fail
        with patch('backend.dataset.Dataset.record_failure',side_effect=PermissionError('failure report locked')), \
                patch('backend.workspace.traceback.print_exc'):
            self.start();self.manager.worker.join(timeout=5)
        self.assertEqual(self.manager.job['status'],'failed')
        self.assertIn('model unavailable',self.manager.job['error'])
        self.assertIn('failure report locked',self.manager.job['error'])

    def test_initial_progress_write_failure_does_not_lock_workspace(self):
        with patch.object(self.manager,'_persist_job',side_effect=PermissionError('progress locked')):
            with self.assertRaises(PermissionError):self.start()
        self.assertEqual(self.manager.job['status'],'failed')
        self.assertIsNone(self.manager.worker)
        self.manager._idle()

    def test_user_stopped_task_cannot_use_failure_recovery(self):
        self.start();self.entered.get(timeout=5);self.manager.stop();self.release.release()
        self.manager.worker.join(timeout=5)
        with self.assertRaisesRegex(ValueError,'已停止'):
            self.manager.retry_incomplete({'job_id':self.manager.job['id'],'dataset_id':self.manager.dataset.dataset_id})
