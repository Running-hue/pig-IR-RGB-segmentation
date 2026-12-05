"""Failure review must retain original RGB pixels and independently saved decisions."""
import base64
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from backend.app import Dataset, ThreadingHTTPServer, make_handler
from backend.core import Image,np,atomic_json,atomic_bytes,discover,png_bytes
from backend.geometry import RGB_VERSION,prepare_frame,backproject_mask
from tests.fixtures.geometry_fixture import calibration
from backend.workspace import Workspace


class FailedReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='RGB失败复核 ')
        self.root=Path(self.tmp.name);self.source=self.root/'raw';self.output=self.root/'results'
        for pig in ['001','002','003']:
            folder=self.source/('pig_'+pig)/'frame';folder.mkdir(parents=True)
            image=np.zeros((120,90,3),np.uint8) if pig!='003' else np.zeros((90,120,3),np.uint8)
            image[:10,:15]=[255,50,70]
            Image.fromarray(image).save(folder/'color.png')
            calibration(folder,rgb_size=(120,90))
        self.rows=discover(self.source,'rgb');self.bad,self.bad2,self.good=self.rows
        self.errors=[{'relative_dir':r['relative_dir'],'error':'原始 RGB 尺寸与实际彩色流 profile 不符'} for r in self.rows[:2]]
        atomic_json(self.output/'dataset.json',{'source':str(self.source),'input_mode':'rgb',
                    'geometry_version':RGB_VERSION,'backend':'sam2','frames':self.rows})
        atomic_json(self.output/'summary.json',{'errors':self.errors})
        dest=self.output/self.good['relative_dir']
        atomic_json(dest/'segmentation.json',{**self.good,'input_mode':'rgb','status':'draft','decision':'keep','revision':0})
        atomic_bytes(dest/'trunk_mask_draft.png',png_bytes(np.full((90,120),255,np.uint8)))
        self.w=Workspace(self.root/'state');self.w.open_results(str(self.output));self.d=self.w.dataset
        self.before={str(p):p.read_bytes() for p in self.source.rglob('*') if p.is_file()}

    def tearDown(self):
        if self.w.export_worker:self.w.export_worker.join(timeout=10)
        self.assertEqual(self.before,{str(p):p.read_bytes() for p in self.source.rglob('*') if p.is_file()})
        self.tmp.cleanup()

    def decide(self,row,decision='keep',revision=0):
        return self.d.decide({'id':row['id'],'revision':revision,'decision':decision,
                             'notes':'测试筛选原因','head_side':'up'})

    def test_two_failed_frames_preview_original_pixels_and_save_all_decisions(self):
        for row in self.rows[:2]:
            self.assertEqual(next(r for r in self.d.listing()['frames'] if r['id']==row['id'])['status'],'failed')
            detail=self.d.detail(row['id'])
            self.assertTrue(detail['geometry_review_only']);self.assertEqual((detail['width'],detail['height']),(90,120))
            self.assertFalse(detail['depth_available']);self.assertFalse(detail['geometry']['pointcloud_ready'])
            with Image.open(io.BytesIO(self.d.media(row['id'],'base'))) as im:
                self.assertEqual(im.size,(90,120));self.assertEqual(im.getpixel((0,0)),(255,50,70))
            with Image.open(io.BytesIO(self.d.media(row['id'],'mask'))) as im:
                self.assertEqual(im.size,(90,120));self.assertIsNone(im.getbbox())
            for revision,decision in enumerate(['keep','reject','unsure']):
                meta=self.decide(row,decision,revision)
                self.assertEqual(meta['decision'],decision);self.assertEqual(meta['status'],'failed')
                self.assertFalse(meta['reviewed']);self.assertEqual(meta['head_side'],'up')
            self.assertEqual(len(self.d.metadata(row)['decision_history']),3)
            self.assertFalse((self.d.dest(row)/'trunk_mask.png').exists())
        reopened=Workspace(self.root/'state').dataset
        self.assertEqual(reopened.detail(self.bad['id'])['decision'],'unsure')
        with self.assertRaisesRegex(ValueError,'更新'):self.decide(self.bad,'keep',0)
        with self.assertRaisesRegex(ValueError,'淘汰原因'):
            self.d.decide({'id':self.bad['id'],'revision':3,'decision':'reject','notes':''})

    def test_exact_1080_by_1920_pixels_remain_portrait_and_strict_geometry_stays_blocked(self):
        folder=Path(self.bad['source_dir'])
        image=np.zeros((1920,1080,3),np.uint8);image[:10,:15]=[255,50,70]
        Image.fromarray(image).save(folder/'color.png');calibration(folder,rgb_size=(1920,1080))
        self.before={str(p):p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        detail=self.d.detail(self.bad['id'])
        self.assertEqual((detail['width'],detail['height']),(1080,1920))
        self.assertIn('1080×1920',detail['geometry']['review_error'])
        self.assertIn('1920×1080',detail['geometry']['review_error'])
        self.assertIn('旋转方式未记录',detail['geometry']['review_error'])
        with self.assertRaisesRegex(ValueError,'profile 不符'):prepare_frame(folder,'rgb')
        with self.assertRaisesRegex(ValueError,'profile 不符'):
            self.d.save({'id':self.bad['id'],'revision':0,'mask':'unused'})
        with self.assertRaisesRegex(ValueError,'profile 不符'):self.d.predict_sam({'id':self.bad['id']})
        with self.assertRaisesRegex(ValueError,'不能生成点云'):
            backproject_mask(folder,np.zeros((1920,1080),np.uint8),detail['geometry'])

    def test_successful_masks_do_not_fall_back_to_unrelated_pixel_grid(self):
        folder=Path(self.good['source_dir'])
        Image.fromarray(np.zeros((120,90,3),np.uint8)).save(folder/'color.png')
        self.before={str(p):p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        with self.assertRaisesRegex(ValueError,'profile 不符'):self.d.detail(self.good['id'])

    def test_failure_decisions_survive_csv_export_reopen_and_reexport(self):
        self.decide(self.bad,'reject');self.decide(self.bad2,'keep')
        for name in ['first','second']:
            self.w.start_export({'dataset_id':self.d.dataset_id,'parent':str(self.root),'name':name,'scope':'keep'})
            self.w.export_worker.join(timeout=10)
            self.assertEqual(self.w.export_job['status'],'completed',self.w.export_job)
            exported=self.root/name
            for filename in ['筛选记录.csv','分割失败记录.csv']:
                rows=list(csv.DictReader(io.StringIO((exported/filename).read_text(encoding='utf-8-sig'))))
                bad=next(r for r in rows if r['采集相对路径']==self.bad['relative_dir'])
                self.assertEqual(bad['筛选'],'淘汰');self.assertEqual(bad['备注'],'测试筛选原因')
                self.assertEqual(bad['猪头侧方向'],'上侧');self.assertEqual(bad['分割状态'],'分割失败')
            self.w.open_results(str(exported));self.d=self.w.dataset
            self.assertEqual(self.d.detail(self.bad['id'])['decision'],'reject')
            self.assertEqual(self.d.detail(self.bad2['id'])['decision'],'keep')
        self.decide(self.bad,'unsure',1)
        self.assertEqual(self.d.metadata(self.bad)['decision'],'unsure')

    def test_http_frame_media_and_decision_endpoints(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.w,'fixture-token'))
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        base=f'http://127.0.0.1:{server.server_port}'
        query=f'id={self.bad["id"]}&dataset_id={self.d.dataset_id}'
        try:
            with urllib.request.urlopen(base+'/api/frame?'+query) as r:
                self.assertTrue(json.load(r)['geometry_review_only'])
            for kind in ['base','mask']:
                with urllib.request.urlopen(base+'/api/image?'+query+'&kind='+kind) as r:
                    with Image.open(io.BytesIO(r.read())) as im:self.assertEqual(im.size,(90,120))
            body=json.dumps({'dataset_id':self.d.dataset_id,'id':self.bad['id'],'revision':0,
                             'decision':'keep','notes':'原图可用','head_side':'left'}).encode()
            request=urllib.request.Request(base+'/api/decide',data=body,
                       headers={'Content-Type':'application/json','X-App-Token':'fixture-token'})
            with urllib.request.urlopen(request) as r:self.assertEqual(json.load(r)['decision'],'keep')
        finally:
            server.shutdown();server.server_close();worker.join(timeout=5)


if __name__=='__main__':unittest.main()
