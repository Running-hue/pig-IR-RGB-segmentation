import base64
import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.auto_review import project_rgb_support, screen_mask
from backend.core import Image, np, png_bytes
from backend.workspace import Workspace
from tests.fixtures.geometry import calibration, profile
from tests.fixtures.sam import RecordingModel


class ConfidentModel(RecordingModel):
    def predict(self, image, prompts, key):
        mask, info = super().predict(image, prompts, key)
        return mask, {**info, 'predicted_quality': .97}


class AutomaticReviewTests(unittest.TestCase):
    def test_projection_follows_depth_and_camera_translation(self):
        depth = np.zeros((6, 8), np.uint16)
        depth[2, 2] = depth[2, 3] = 1000
        intrinsics = [100, 0, 4, 0, 100, 3, 0, 0, 1]
        ir = {'camera_matrix': intrinsics, 'distortion_coefficients_opencv': [0] * 8}
        rgb = {'depth_profile': profile(8, 6, fx=100)}
        rgb['depth_profile']['intrinsic']['fy'] = 100
        extrinsics = {'rotation_row_major': [1, 0, 0, 0, 1, 0, 0, 0, 1], 'translation_mm': [10, 0, 0]}
        rgb_mask = np.zeros_like(depth)
        rgb_mask[2, 3] = 255
        fg, known = project_rgb_support(depth, ir, rgb, extrinsics, rgb_mask, np.ones_like(depth, dtype=bool))
        self.assertEqual(np.argwhere(fg).tolist(), [[2, 2]])
        self.assertEqual(np.argwhere(known).tolist(), [[2, 2], [2, 3]])

    def test_strong_rgb_agreement_can_confirm_low_ir_score(self):
        mask = np.zeros((60, 80), np.uint8)
        mask[15:45, 20:60] = 255
        stats = {'area_ratio': .25, 'valid_depth_ratio': .95, 'components': 1}
        geometry = {'status': 'verified', 'pointcloud_ready': True, 'input_mode': 'infrared'}
        info = {'predicted_quality': .60}
        support = {'applied': False, 'coverage': .87, 'agreement': .98, 'rgb_quality': .97}
        self.assertEqual(screen_mask(mask, stats, geometry, info, 'stereo', support)['decision'], 'keep')
        self.assertEqual(screen_mask(mask, stats, geometry, info, 'stereo', {**support, 'agreement': .89})['decision'], 'unsure')

    @patch('backend.sam_backend.ready', return_value=True)
    def test_batch_decisions_export_and_superseding_automatic_mask(self, _ready):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'raw'
            for frame in ('good', 'incorrect_size', 'without_depth'):
                folder = source / 'itof' / 'pig_1' / frame
                folder.mkdir(parents=True)
                h, w = (160, 120) if frame == 'incorrect_size' else (120, 160)
                Image.fromarray(np.zeros((h, w, 3), np.uint8)).save(folder / 'color.png')
                if frame != 'without_depth':
                    np.save(folder / 'depth_aligned_to_color_mm.npy', np.full((120, 160), 1000, np.uint16))
                calibration(folder, rgb_size=(160, 120))
            workspace = Workspace(root / 'state', model_factory=ConfidentModel)
            workspace.start({'source': str(source), 'parent': str(root), 'name': 'output',
                             'input_mode': 'rgb', 'automatic': True})
            workspace.worker.join(15)
            self.assertFalse(workspace.worker.is_alive())
            self.assertEqual(workspace.job['status'], 'completed')
            self.assertEqual(workspace.job['screening'], {'keep': 1, 'reject': 1, 'unsure': 1, 'refined': 0})
            dataset = workspace.dataset
            good = next(row for row in dataset.rows if row['capture_id'] == 'good')
            meta = dataset.metadata(good)
            self.assertFalse(meta['reviewed'])
            self.assertEqual(meta['automatic_review']['mask_file'], 'trunk_mask_draft.png')
            self.assertFalse((dataset.dest(good) / 'trunk_mask.png').exists())
            workspace.start_export({'dataset_id': dataset.dataset_id, 'parent': str(root),
                                    'name': 'kept', 'scope': 'keep'})
            workspace.export_worker.join(15)
            self.assertEqual(workspace.export_job['status'], 'completed')
            with (root / 'kept' / '筛选记录.csv').open(encoding='utf-8-sig') as report:
                records = {row['采集时间']: row for row in csv.DictReader(report)}
            self.assertEqual({k: v['筛选'] for k, v in records.items()},
                             {'good': '保留', 'incorrect_size': '淘汰', 'without_depth': '待定'})
            self.assertEqual(records['good']['成果已导出'], '是')
            self.assertEqual(records['without_depth']['成果已导出'], '否')
            self.assertIn('尺寸', records['incorrect_size']['自动筛选原因'])
            self.assertEqual(records['good']['头侧方向'], '尚未记录')
            mask = np.zeros((120, 160), np.uint8)
            mask[30:90, 40:120] = 255
            png = 'data:image/png;base64,' + base64.b64encode(png_bytes(mask)).decode()
            edited = dataset.save({'id': good['id'], 'revision': 0, 'mask': png})
            self.assertEqual(edited['decision'], 'pending')
            self.assertIsNone(edited['automatic_review']['mask_file'])
