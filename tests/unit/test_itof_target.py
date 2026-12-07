"""Automatic target recovery, conservative selection and provenance without SAM."""
from contextlib import nullcontext
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.core import np, Image, mask_stats
from backend.itof_target import infer_target, make_seed, target_prompts, depth_target, metrics, trim_thin_appendage
from backend.auto_review import screen_mask
from backend.sam_backend import SAMPredictor
from backend.sam_batch import segment_frame


class SequenceModel:
    supports_multimask=True
    def __init__(self,outputs):self.outputs=iter(outputs);self.calls=[]
    def predict(self,image,prompts,key=None,**kwargs):
        self.calls.append({'prompts':prompts,'key':key,**kwargs})
        output=next(self.outputs)
        if isinstance(output,Exception):raise output
        if kwargs.get('multimask_output'):
            masks=np.stack([item[0]>0 for item in output]);scores=np.array([item[1] for item in output])
            index=kwargs['candidate_selector'](masks,scores)
            mask=(masks[index]>0).astype(np.uint8)*255;score=float(scores[index])
        else:mask,score=output
        self.last_raw_mask=mask.copy()
        return mask.copy(),{'predicted_quality':score,'prompts':prompts}


class IToFTargetTests(unittest.TestCase):
    def setUp(self):
        self.mask=np.zeros((120,160),np.uint8);self.mask[40:80,30:135]=255
        self.gray=np.where(self.mask>0,180,15).astype(np.uint8)
        self.depth=np.where(self.mask>0,1000,1800).astype(np.uint16)
        self.geometry={'status':'verified','pointcloud_ready':True,'input_mode':'infrared',
                       'version':'infrared-depth-native-v1','coordinate_space':'depth_native'}

    def test_confident_agreement_retains_original_pixels_with_two_calls(self):
        other=self.mask.copy();other[39,35:130]=255
        model=SequenceModel([(self.mask,.98),(other,.99)])
        mask,info,attempts=infer_target(model,self.gray,self.mask,'same-image')
        self.assertTrue(np.array_equal(mask,self.mask))
        self.assertEqual(len(model.calls),2)
        self.assertEqual(info['itof_target']['status'],'consistent')
        self.assertFalse(info['itof_target']['changed'])
        self.assertEqual(len(attempts),2)
        self.assertEqual({call['key'] for call in model.calls},{'same-image'})

    def test_collapsed_prediction_recovers_with_two_agreeing_alternatives(self):
        tiny=np.zeros_like(self.mask);tiny[55:65,75:85]=255
        wrong=np.zeros_like(self.mask);wrong[5:25,5:90]=255
        model=SequenceModel([(tiny,.99),(self.mask,.96),[(wrong,.999),(self.mask,.98)]])
        mask,info,attempts=infer_target(model,self.gray,self.mask,'frame')
        self.assertTrue(np.array_equal(mask,self.mask))
        trace=info['itof_target']
        self.assertEqual(trace['status'],'consistent');self.assertTrue(trace['changed'])
        self.assertEqual(trace['selected_strategy'],'point_multimask')
        self.assertTrue(np.array_equal(attempts[trace['selected_attempt']]['raw'],self.mask))

    def test_neighbor_leakage_not_preferred_for_slightly_higher_model_score(self):
        merged=self.mask.copy();merged[10:45,85:150]=255
        model=SequenceModel([(merged,.99),(self.mask,.97),(self.mask,.98),[(merged,.999),(self.mask,.98)]])
        mask,info,_=infer_target(model,self.gray,self.mask,'frame')
        self.assertTrue(np.array_equal(mask,self.mask))
        self.assertEqual(info['itof_target']['status'],'consistent')
        self.assertTrue(info['itof_target']['changed'])

    def test_disagreement_is_bounded_and_sent_to_unsure(self):
        masks=[]
        for x,y,w,h in [(0,35,35,50),(125,35,35,50),(35,5,70,40),(35,75,70,40)]:
            mask=self.mask.copy();mask[y:y+h,x:x+w]=255;masks.append(mask)
        model=SequenceModel([(masks[0],.98),(masks[1],.98),[(masks[2],.98)],(masks[3],.98)])
        mask,info,_=infer_target(model,self.gray,self.mask,'frame')
        self.assertEqual(len(model.calls),4)
        self.assertEqual(info['itof_target']['status'],'uncertain')
        review=screen_mask(mask,mask_stats(mask,self.depth),self.geometry,info,'itof')
        self.assertEqual(review['decision'],'unsure')
        self.assertTrue(any('自动提示结果不一致' in reason for reason in review['reasons']))

    def test_missing_depth_does_not_trim_ir_silhouette(self):
        model=SequenceModel([(self.mask,.98),(self.mask,.98)])
        mask,_,_=infer_target(model,self.gray,self.mask,'frame')
        self.assertTrue(np.array_equal(mask,self.mask))
        with patch('backend.itof_target.auto_segment',side_effect=ValueError('深度不足')):
            seed,reason=make_seed(self.gray,np.zeros_like(self.depth))
        self.assertTrue(seed.any());self.assertEqual(reason,'深度不足')

    def test_long_thin_appendage_is_removed_and_short_tail_stays(self):
        mask=np.zeros((480,640),np.uint8)
        mask[180:300,160:500]=255
        mask[228:244,40:160]=255
        mask[232:248,500:522]=255
        trimmed,removed=trim_thin_appendage(mask)
        self.assertGreater(removed,400)
        self.assertFalse(trimmed[228:244,40:140].any())
        self.assertTrue(trimmed[180:300,180:480].all())
        self.assertTrue(trimmed[232:248,500:522].all())
        body=mask.copy();body[228:244,40:160]=0
        unchanged,kept=trim_thin_appendage(body)
        self.assertEqual(kept,0)
        self.assertTrue(np.array_equal(unchanged,body))
        gray=np.where(mask>0,180,15).astype(np.uint8)
        model=SequenceModel([(mask,.98),(mask,.98)])
        result,info,_=infer_target(model,gray,mask,'thin-bar')
        self.assertGreater(info['itof_target']['thin_appendage_px'],400)
        self.assertFalse(result[228:244,40:140].any())
        self.assertTrue(result[232:248,500:522].all())
        self.assertTrue(result[200:280,220:420].all())

    def test_blank_frame_does_not_invent_a_foreground(self):
        with self.assertRaises(ValueError):make_seed(np.zeros_like(self.gray),np.zeros_like(self.depth))

    def test_points_stay_in_connected_body_core(self):
        seed=self.mask.copy();seed[5:20,5:20]=255
        prompts,core=target_prompts(seed)
        self.assertGreaterEqual(len(prompts['points']),2)
        for x,y in prompts['points']:
            self.assertTrue(core[y,x]);self.assertTrue(self.mask[y,x])

    def test_seed_touching_neighbor_does_not_make_correct_target_uncertain(self):
        seed=self.mask.copy();seed[3:37,95:155]=255;seed[34:46,112:132]=255
        prompts,core=target_prompts(seed)
        self.assertGreater(float(((self.mask>0)&core).sum()/core.sum()),.95)
        model=SequenceModel([(self.mask,.98),(self.mask,.99)])
        result,info,_=infer_target(model,self.gray,seed,'touching-neighbor')
        self.assertEqual(info['itof_target']['status'],'consistent')
        self.assertEqual(len(model.calls),2)
        self.assertTrue(np.array_equal(result,self.mask))

    def test_widely_merged_seed_is_not_forced_to_auto_keep(self):
        seed=self.mask.copy();seed[10:44,90:155]=255;seed[38:50,110:138]=255
        model=SequenceModel([(self.mask,.98),(self.mask,.99),[(self.mask,.99)],(self.mask,.99)])
        result,info,_=infer_target(model,self.gray,seed,'ambiguous-overlap')
        self.assertTrue(np.array_equal(result,self.mask))
        self.assertEqual(info['itof_target']['status'],'uncertain')
        review=screen_mask(result,mask_stats(result,self.depth),self.geometry,info,'itof')
        self.assertEqual(review['decision'],'unsure')

    def test_failed_extra_predictions_do_not_automatically_pass_original(self):
        model=SequenceModel([(self.mask,.99),RuntimeError('probe failed'),RuntimeError('multi failed'),RuntimeError('box failed')])
        mask,info,_=infer_target(model,self.gray,self.mask,'frame')
        self.assertTrue(np.array_equal(mask,self.mask))
        self.assertEqual(info['itof_target']['status'],'uncertain')
        self.assertEqual(len(info['itof_target']['errors']),3)

    def test_segment_saves_chosen_raw_mask_and_retry_history(self):
        tiny=np.zeros_like(self.mask);tiny[55:65,75:85]=255
        model=SequenceModel([(tiny,.99),(self.mask,.96),[(self.mask,.98)]])
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);row={'source_dir':str(root/'raw'),'relative_dir':'pig_7/capture_1','pig_id':'7','capture_id':'capture_1','camera_type':'itof'}
            with patch('backend.sam_batch.prepare_frame',return_value=(self.gray,self.depth,self.geometry,np.ones_like(self.mask,bool))),patch('backend.sam_batch.input_fingerprint',return_value={}),patch('backend.sam_batch.write_geometry'),patch('backend.itof_target.auto_segment',return_value=self.mask):
                meta=segment_frame(row,root/'output',model,automatic=True)
            dest=root/'output'/row['relative_dir']
            self.assertEqual(meta['decision'],'keep')
            self.assertFalse(meta['reviewed'])
            self.assertTrue(np.array_equal(np.asarray(Image.open(dest/'pig_mask_sam2_raw.png')),self.mask))
            self.assertTrue((dest/'trunk_mask_before_refinement.png').exists())
            self.assertEqual(len(list((dest/'model_attempts').iterdir())),3)
            saved=json.loads((dest/'segmentation.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['automatic_review']['itof_target']['selected_strategy'],'point_multimask')

    def test_multimask_adapter_uses_selector_and_retains_selected_raw(self):
        model=SAMPredictor.__new__(SAMPredictor)
        class Torch:inference_mode=staticmethod(nullcontext)
        masks=np.stack([np.ones_like(self.mask,bool),self.mask>0])
        class Predictor:
            def set_image(self,image):pass
            def predict(self,**kwargs):
                self.multimask=kwargs['multimask_output'];return masks,np.array([.99,.95]),None
        model.torch=Torch();model.predictor=Predictor();model.current=None
        model.lock=threading.RLock();model.device='cpu';model.checkpoint_sha256='test'
        result,info=model.predict(self.gray,{'points':[[80,60]],'labels':[1]},multimask_output=True,candidate_selector=lambda masks,scores:1)
        self.assertTrue(model.predictor.multimask)
        self.assertEqual(info['selected_candidate'],1)
        self.assertTrue(np.array_equal(result,self.mask))
        self.assertTrue(np.array_equal(model.last_raw_mask,self.mask))


class DepthGuidanceTests(unittest.TestCase):
    def setUp(self):
        self.target=np.zeros((320,400),np.uint8);self.target[135:225,50:360]=255
        self.neighbor=np.zeros_like(self.target);self.neighbor[25:105,80:350]=255
        self.seed=self.target|self.neighbor;self.seed[90:150,180:260]=255
        self.depth=np.full(self.seed.shape,1600,np.float32)
        self.depth[self.target>0]=700;self.depth[self.neighbor>0]=710
        self.gray=np.where(self.seed>0,180,20).astype(np.uint8)

    def test_depth_separates_merged_seed_and_marks_cross_body_neighbor(self):
        prompts,core,exclusions,details=depth_target(self.seed,self.depth)
        self.assertEqual(details['status'],'used')
        self.assertGreater(float(((self.target>0)&core).sum()/core.sum()),.99)
        self.assertEqual(len(exclusions),1)
        for (x,y),label in zip(prompts['points'],prompts['labels']):
            self.assertTrue((self.target if label else self.neighbor)[y,x])
            self.assertTrue(np.isfinite(self.depth[y,x]) and self.depth[y,x]>0)

    def test_missing_sparse_invalid_or_mismatched_depth_falls_back(self):
        self.assertIsNone(depth_target(self.seed,None))
        for invalid in [0,np.nan,np.inf]:
            depth=np.full(self.seed.shape,invalid,np.float32)
            self.assertIsNone(depth_target(self.seed,depth))
        self.assertIsNone(depth_target(self.seed,self.depth[:30]))
        sparse=np.zeros_like(self.depth);sparse[170:175,200:205]=700
        self.assertIsNone(depth_target(self.seed,sparse))

    def test_longitudinal_surface_fragment_is_not_a_negative(self):
        seed=self.target.copy();depth=np.full_like(self.depth,1600)
        seed[140:220,3:35]=255;depth[seed>0]=700
        prompts,_,exclusions,_=depth_target(seed,depth)
        self.assertNotIn(0,prompts['labels']);self.assertEqual(exclusions,[])

    def test_circular_surface_does_not_guess_body_axis(self):
        seed=np.zeros_like(self.target)
        from backend.core import cv2
        cv2.circle(seed,(220,175),45,255,-1);cv2.circle(seed,(220,50),35,255,-1)
        depth=np.where(seed>0,700,1600).astype(np.float32)
        prompts,_,exclusions,_=depth_target(seed,depth)
        self.assertNotIn(0,prompts['labels']);self.assertEqual(exclusions,[])

    def test_neighbor_core_check_rejects_point_hole_in_merged_prediction(self):
        prompts,core,exclusions,_=depth_target(self.seed,self.depth)
        merged=self.seed.copy()
        for (x,y),label in zip(prompts['points'],prompts['labels']):
            if not label:merged[y,x]=0
        measure=metrics(merged,{'predicted_quality':.999},core,prompts['points'][0],exclusions)
        self.assertGreater(measure['neighbor_core_overlap'],.99)
        self.assertFalse(measure['plausible'])

    def test_two_independent_retries_recover_target_from_merged_original(self):
        model=SequenceModel([(self.seed,.999),(self.target,.96),[(self.seed,.999),(self.target,.98)]])
        mask,info,attempts=infer_target(model,self.gray,self.seed,'depth-frame',depth=self.depth)
        self.assertTrue(np.array_equal(mask,self.target))
        trace=info['itof_target']
        self.assertEqual(trace['status'],'consistent');self.assertTrue(trace['changed'])
        self.assertFalse(trace['attempts'][0]['plausible'])
        self.assertGreater(trace['attempts'][0]['neighbor_core_overlap'],.9)
        self.assertTrue(trace['depth_guidance']['background_points'])
        self.assertEqual(len(model.calls),3)
        self.assertIn(0,model.calls[1]['prompts']['labels'])
        self.assertIn(0,model.calls[2]['prompts']['labels'])
        self.assertTrue(np.array_equal(attempts[trace['selected_attempt']]['raw'],self.target))

    def test_persistent_neighbor_leakage_cannot_pass_on_high_scores(self):
        model=SequenceModel([(self.seed,.999),(self.seed,.999),[(self.seed,.999)],(self.seed,.999)])
        _,info,_=infer_target(model,self.gray,self.seed,'depth-frame',depth=self.depth)
        self.assertEqual(info['itof_target']['status'],'uncertain')
        self.assertEqual(len(model.calls),4)
        self.assertTrue(all(not a['plausible'] for a in info['itof_target']['attempts']))

    def test_depth_holes_do_not_remove_ir_silhouette(self):
        depth=self.depth.copy();depth[135:145,50:360]=0
        model=SequenceModel([(self.target,.98),(self.target,.99)])
        mask,info,_=infer_target(model,self.gray,self.seed,'hole-frame',depth=depth)
        self.assertEqual(info['itof_target']['depth_guidance']['status'],'used')
        self.assertTrue(np.array_equal(mask,self.target))
        self.assertTrue(mask[(depth==0)&(self.target>0)].all())

    def test_unverified_geometry_does_not_enable_depth_guidance(self):
        geometry={'status':'unverified','pointcloud_ready':False,'input_mode':'infrared',
                  'version':'infrared-depth-native-v1','coordinate_space':'infrared_native'}
        model=SequenceModel([(self.target,.98),(self.target,.99),[(self.target,.99)],(self.target,.99)])
        with tempfile.TemporaryDirectory() as temp:
            row={'source_dir':temp,'relative_dir':'capture','pig_id':'7','capture_id':'a','camera_type':'itof'}
            with patch('backend.sam_batch.prepare_frame',return_value=(self.gray,self.depth,geometry,np.ones_like(self.target,bool))),patch('backend.sam_batch.input_fingerprint',return_value={}),patch('backend.sam_batch.write_geometry'),patch('backend.itof_target.auto_segment',return_value=self.seed):
                meta=segment_frame(row,Path(temp)/'result',model,automatic=True)
        self.assertEqual(meta['model_info']['itof_target']['depth_guidance']['status'],'unavailable')
        self.assertEqual(meta['decision'],'unsure')

    def test_ir_depth_sync_warning_disables_depth_guidance(self):
        geometry={'status':'verified','pointcloud_ready':True,'input_mode':'infrared',
                  'version':'infrared-depth-native-v1','coordinate_space':'depth_native',
                  'warnings':['红外与深度不是同一 FrameSet，需核查运动造成的时序误差']}
        model=SequenceModel([(self.target,.98),(self.target,.99),[(self.target,.99)],(self.target,.99)])
        with tempfile.TemporaryDirectory() as temp:
            row={'source_dir':temp,'relative_dir':'capture','pig_id':'7','capture_id':'a','camera_type':'itof'}
            with patch('backend.sam_batch.prepare_frame',return_value=(self.gray,self.depth,geometry,np.ones_like(self.target,bool))),patch('backend.sam_batch.input_fingerprint',return_value={}),patch('backend.sam_batch.write_geometry'),patch('backend.itof_target.auto_segment',return_value=self.seed):
                meta=segment_frame(row,Path(temp)/'result',model,automatic=True)
        self.assertEqual(meta['model_info']['itof_target']['depth_guidance']['status'],'unavailable')
        self.assertEqual(meta['decision'],'unsure')
