#!/usr/bin/env python3
"""Loopback-only mask editor; source data are opened read-only."""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import webbrowser

from .core import (Image, np, atomic_bytes, atomic_json, discover, input_fingerprint,
                  mask_stats, overlay, png_bytes, read_frame, stamp, validate_output,
                  write_draft, read_input, input_mode)

APP_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = APP_DIR / 'frontend'

from .geometry import (prepare_frame, write_geometry, validate_mask_region, RGB_VERSION, RGB_LEGACY, unverified_geometry)


class ThreadingHTTPServer(_ThreadingHTTPServer):
    def server_bind(self):
        # On Windows SO_REUSEADDR can let an old and a new process share the
        # editor port. Bind exclusively so every request reaches this instance.
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.allow_reuse_address=False
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


class Dataset:
    def __init__(self, source, output, rows=None, mode=None):
        self.source, self.output = validate_output(source, output)
        manifest=self.output/'dataset.json'
        saved=json.loads(manifest.read_text()) if manifest.is_file() else {}
        self.input_mode=input_mode(saved.get('input_mode','infrared') if mode is None else mode)
        self.geometry_version=saved.get('geometry_version',RGB_LEGACY if self.input_mode=='rgb' else None)
        if self.input_mode=='rgb' and self.geometry_version not in {RGB_VERSION,RGB_LEGACY}:
            raise ValueError('未知的 RGB 成果几何版本，不能直接打开')
        self.rows = discover(self.source,self.input_mode) if rows is None else rows
        self.by_id = {r['id']: r for r in self.rows}
        self.dataset_id = secrets.token_urlsafe(16)
        self.lock = threading.RLock()
        self.sam = None
        self.sam_predictions = {}
        self._failure_cache = (None, {})

    def frame_input(self,row):
        return prepare_frame(row['source_dir'],self.input_mode,self.geometry_version)

    def failure_records(self):
        paths=[self.output/name for name in ['dataset.json','summary.json','batch_job.json']]
        signature=tuple((p.stat().st_mtime_ns,p.stat().st_size) if p.is_file() else None for p in paths)
        if self._failure_cache[0]!=signature:
            records={}
            for path in paths:
                if not path.is_file():continue
                report=json.loads(path.read_text(encoding='utf-8'))
                entries=report.get('segmentation_failures' if path.name=='dataset.json' else 'errors',[])
                if not isinstance(entries,list) or any(not isinstance(entry,dict) for entry in entries):
                    raise ValueError('成果中的分割失败记录格式不正确')
                for entry in entries:
                    rel=entry.get('relative_dir')
                    if not isinstance(rel,str):raise ValueError('分割失败记录包含无效的采集相对路径')
                    if rel:records[rel]={**records.get(rel,{}),**entry}
            self._failure_cache=(signature,records)
        return self._failure_cache[1]

    def review_input(self,row):
        """Preview failed RGB sources without guessing their calibrated coordinates."""
        try:
            return self.frame_input(row)
        except (ValueError,OSError) as exc:
            meta=self.metadata(row)
            if self.input_mode!='rgb' or meta['status'] not in {'pending','failed'}:
                raise
            # An existing mask must never be silently overlaid in another pixel grid.
            if any((self.dest(row)/name).exists() for name in ['trunk_mask.png','trunk_mask_working.png','trunk_mask_draft.png']):
                raise
            with Image.open(Path(row['source_dir'])/'color.png') as im:
                image=np.asarray(im.convert('RGB')).copy()
            reason=str(exc)
            geometry=unverified_geometry('rgb',image.shape[:2],reason)
            geometry.update(version='rgb-original-review-v1',review_only=True,
                            image_transform='identity_original_rgb',review_error=reason)
            return image,None,geometry,np.ones(image.shape[:2],bool)

    def editable_geometry(self):
        if self.input_mode=='rgb' and self.geometry_version==RGB_LEGACY:
            raise ValueError('旧 RGB 成果未做几何校正，仅供查看和筛选；请新建 RGB 分割任务，不可在旧掩码上切换去畸变底图')

    def row(self, frame_id):
        if frame_id not in self.by_id:
            raise ValueError('找不到该次采集')
        return self.by_id[frame_id]

    def dest(self, row):
        path = self.output / row['relative_dir']
        if self.output not in path.resolve().parents:
            raise ValueError('输出路径不合法')
        return path

    def metadata(self, row):
        p = self.dest(row)/'segmentation.json'
        if p.exists():
            meta=json.loads(p.read_text())
            if input_mode(meta.get('input_mode','infrared'))!=self.input_mode:
                raise ValueError('帧的分割输入与成果目录模式不一致，请核查成果文件')
            return {**meta,'input_mode':self.input_mode}
        failure=self.failure_records().get(row['relative_dir'])
        return {**(failure or {}),**row,'input_mode':self.input_mode,
                'status':'failed' if failure else 'pending','reviewed':False,
                'revision':(failure or {}).get('revision',0),
                'segmentation_error':(failure or {}).get('error',''),'stats':{}}

    def listing(self):
        with self.lock:
            rows = []
            for r in self.rows:
                meta = self.metadata(r)
                rows.append({**r, **{k:meta.get(k) for k in ['status','reviewed','revision']},
                             'decision':meta.get('decision','pending')})
        from .sam_backend import ready
        dataset_file = self.output/'dataset.json'
        backend = json.loads(dataset_file.read_text()).get('backend','grabcut') if dataset_file.exists() else 'grabcut'
        return {'source': str(self.source), 'output': str(self.output), 'frames': rows,
                'dataset_id':self.dataset_id,'input_mode':self.input_mode,'geometry_version':self.geometry_version,
                'geometry_legacy':self.input_mode=='rgb' and self.geometry_version==RGB_LEGACY,
                'backend':backend, 'sam_ready':ready(),
                'pigs': len({r['pig_id'] for r in rows})}

    def detail(self, frame_id):
        with self.lock:
            row = self.row(frame_id)
            meta = self.metadata(row)
            gray, depth, geometry, valid = self.review_input(row)
            review_only=geometry.get('review_only',False)
            if meta['status']=='failed' and meta.get('segmentation_error'):
                meta={**meta,'stats':{**meta.get('stats',{}),'warnings':list(dict.fromkeys([
                    *meta.get('stats',{}).get('warnings',[]),meta['segmentation_error']]))}}
            if review_only:
                meta={**meta,'status':'failed','segmentation_error':meta.get('segmentation_error') or geometry['review_error'],
                      'stats':{**meta.get('stats',{}),'valid_depth_ratio':None,
                               'warnings':list(dict.fromkeys([*meta.get('stats',{}).get('warnings',[]),*geometry['warnings']]))}}
            if self.input_mode=='rgb' and self.geometry_version==RGB_LEGACY:
                meta={**meta,'stats':{**meta.get('stats',{}),'valid_depth_ratio':None}}
            return {**meta, 'revision': meta.get('revision', 0),
                    'geometry':geometry,'geometry_legacy':self.input_mode=='rgb' and self.geometry_version==RGB_LEGACY,
                    'geometry_review_only':review_only,
                    'width': gray.shape[1], 'height': gray.shape[0],
                    'reference_available':(Path(row['source_dir'])/('infrared.png' if self.input_mode=='rgb' else 'color.png')).is_file(),
                    'depth_available':depth is not None}

    def media(self, frame_id, kind):
        row = self.row(frame_id)
        dest = self.dest(row)
        if kind == 'base':
            return png_bytes(self.review_input(row)[0])
        if kind == 'reference':
            if self.input_mode == 'rgb':
                with Image.open(Path(row['source_dir'])/'infrared.png') as im:
                    array=np.asarray(im)
                from .core import normalize_ir
                return png_bytes(normalize_ir(array))
            return (Path(row['source_dir'])/'color.png').read_bytes()
        if kind == 'depth':
            _,depth,_,_=self.frame_input(row)
            if depth is None:
                raise ValueError('没有对齐 RGB 的深度数组')
            valid=np.isfinite(depth)&(depth>0)
            preview=np.zeros(depth.shape,np.uint8)
            if valid.any():
                lo,hi=np.percentile(depth[valid],[1,99])
                preview[valid]=(255-np.clip((depth[valid]-lo)/max(1,hi-lo),0,1)*254).astype(np.uint8)
            return png_bytes(preview)
        if kind == 'color':
            path = Path(row['source_dir'])/'color.png'
            return path.read_bytes()
        if kind == 'infrared':
            path = dest/'infrared_display.png'
            return path.read_bytes() if path.exists() else png_bytes(read_frame(row['source_dir'])[0])
        if kind == 'mask':
            meta = self.metadata(row)
            name = 'trunk_mask_working.png' if meta.get('status') in {'corrected','reviewed'} else 'trunk_mask_draft.png'
            path = dest/name
            if not path.exists():
                gray, _, _, _ = self.review_input(row)
                return png_bytes(np.zeros(gray.shape[:2], np.uint8))
            with Image.open(path) as im:
                image,_,_,_=self.frame_input(row)
                if im.size != (image.shape[1],image.shape[0]):
                    raise ValueError('已保存掩码尺寸与所选输入图像不一致')
            return path.read_bytes()
        if kind == 'draft':
            return (dest/'trunk_mask_draft.png').read_bytes()
        raise ValueError('不支持的图片类型')

    def generate(self, frame_id):
        with self.lock:
            if self.input_mode != 'infrared':
                raise ValueError('传统初稿仅支持红外；RGB 请使用 SAM 或手工勾画')
            row = self.row(frame_id)
            meta = self.metadata(row)
            if meta['status'] in {'corrected', 'reviewed'}:
                raise ValueError('已有人工修正；请使用“恢复自动初稿”在画布中比较，避免覆盖进度')
            return write_draft(row, self.output)

    def predict_sam(self, payload):
        # Inference changes only the preview; saving remains a separate action.
        with self.lock:
            self.editable_geometry()
            row = self.row(payload['id'])
            gray, _, geometry, valid = self.frame_input(row)
            if self.sam is None:
                from .sam_backend import SAMPredictor
                self.sam = SAMPredictor()
            mask, info = self.sam.predict(gray, payload.get('prompts',{}), key=self.input_mode+':'+str(Path(row['source_dir']).resolve())+':'+geometry.get('geometry_id',''))
            info['input_mode']=self.input_mode
            info['geometry_version']=geometry['version']
            mask=mask.copy();mask[~valid]=0
            if not mask.any():
                raise ValueError('SAM 返回空掩码，请调整提示点或框')
            prediction_id = secrets.token_urlsafe(24)
            self.sam_predictions[prediction_id] = {'frame_id':row['id'], 'info':info,
                                                  'geometry_id':geometry.get('geometry_id'),
                                                  'raw':png_bytes(self.sam.last_raw_mask)}
            while len(self.sam_predictions)>32:
                self.sam_predictions.pop(next(iter(self.sam_predictions)))
            return {'mask':'data:image/png;base64,'+base64.b64encode(png_bytes(mask)).decode(),
                    'prediction_id':prediction_id, 'model_info':info}

    def save(self, payload):
        with self.lock:
            self.editable_geometry()
            row = self.row(payload['id'])
            old = self.metadata(row)
            revision = old.get('revision', 0)
            if payload.get('revision', 0) != revision:
                raise ValueError('这张图已在其他页面保存，请重新载入后再修改')
            prediction = None
            if payload.get('sam_prediction_id'):
                prediction = self.sam_predictions.get(payload['sam_prediction_id'])
                if not prediction or prediction['frame_id']!=row['id']:
                    raise ValueError('SAM 预览已失效，请重新运行模型后保存')
            gray, depth, geometry, valid = self.frame_input(row)
            if prediction and prediction.get('geometry_id')!=geometry.get('geometry_id'):
                raise ValueError('SAM 预览之后输入或标定发生变化，请重新运行模型')
            previous_geometry=old.get('geometry',{})
            if previous_geometry.get('geometry_id') and previous_geometry['geometry_id']!=geometry.get('geometry_id'):
                raise ValueError('相机标定或几何来源发生变化，请核查后重新分割')
            encoded = payload.get('mask', '')
            if not encoded.startswith('data:image/png;base64,'):
                raise ValueError('掩码必须是 PNG 图片')
            raw = base64.b64decode(encoded.split(',', 1)[1], validate=True)
            im = Image.open(io.BytesIO(raw))
            if im.size != (gray.shape[1], gray.shape[0]):
                raise ValueError('掩码尺寸必须与所选原始图像完全相同')
            mask = np.asarray(im.convert('L'))
            if not np.isin(mask, [0, 255]).all():
                raise ValueError('掩码像素只能是 0 和 255')
            if not mask.any():
                raise ValueError('掩码为空，请先勾画可见躯干')
            validate_mask_region(mask,valid)
            reviewed = payload.get('reviewed') is True
            direction = payload.get('head_side', 'unknown')
            if direction not in {'left','right','up','down','unknown'}:
                raise ValueError('头侧方向无效')
            if reviewed and direction == 'unknown':
                raise ValueError('确认合格前，请记录图中的头侧方向')
            decision = payload.get('decision')
            if decision is not None and decision not in {'keep','reject','unsure','pending'}:
                raise ValueError('筛选状态无效')
            if decision == 'reject' and not str(payload.get('notes','')).strip():
                raise ValueError('请在备注中填写淘汰原因')
            hashes = input_fingerprint(row['source_dir'],self.input_mode,self.geometry_version)
            if old.get('source_sha256') and old['source_sha256'] != hashes:
                raise ValueError('原始图像或对应深度文件发生变化，请先核查数据源')
            dest = self.dest(row)
            mask_png = png_bytes(mask)
            overlay_png = png_bytes(overlay(gray, mask))
            meta = {**old, **row, 'status': 'reviewed' if reviewed else 'corrected',
                    'reviewed': reviewed, 'revision': revision+1, 'saved_at': stamp(),
                    'head_side': direction, 'notes': str(payload.get('notes',''))[:4000],
                    'shape_hw': list(mask.shape), 'source_sha256': hashes,'input_mode':self.input_mode,
                    'coordinate_space':geometry['coordinate_space'],'geometry':geometry,
                    'depth_file':'depth_aligned_to_color_mm.npy' if self.input_mode=='rgb' and depth is not None else ('depth_mm.npy' if self.input_mode=='infrared' else None),
                    'stats': mask_stats(mask, depth),
                    'initial_method': old.get('initial_method', old.get('method', 'manual')),
                    'method': 'manual_correction'}
            if decision is not None:
                meta['decision'] = decision
                meta['decision_at'] = stamp()
                meta['decision_history'] = [*old.get('decision_history', []),
                    {'at':meta['decision_at'],'decision':decision,'notes':meta['notes']}]
            if prediction:
                meta['last_sam_prediction'] = prediction['info']
                meta['method'] = 'sam2_assisted_manual_correction'
            if reviewed:
                meta['stats']['warnings'] = [w for w in meta['stats']['warnings'] if '待人工确认' not in w]
            # Each saved revision is retained independently.
            write_geometry(dest,geometry,valid)
            if self.input_mode=='rgb':atomic_bytes(dest/'color_display.png',png_bytes(gray))
            rev = dest/'revisions'/f'{revision+1:05d}'
            atomic_bytes(rev/'mask.png', mask_png)
            atomic_json(rev/'segmentation.json', meta)
            if prediction:
                atomic_bytes(rev/'sam_raw_prediction.png',prediction['raw'])
            atomic_bytes(dest/'trunk_mask_working.png', mask_png)
            atomic_bytes(dest/'overlay_working.png', overlay_png)
            if reviewed:
                atomic_bytes(dest/'trunk_mask.png', mask_png)
                atomic_bytes(dest/'overlay.png', overlay_png)
            else:
                # Do not leave a stale approved mask beside a newer unreviewed edit.
                for name in ['trunk_mask.png','overlay.png']:
                    p = dest/name
                    if p.exists():
                        p.unlink()
            atomic_json(dest/'segmentation.json', meta)
            return meta

    def decide(self, payload):
        with self.lock:
            row=self.row(payload['id'])
            old=self.metadata(row)
            if payload.get('revision')!=old.get('revision',0):
                raise ValueError('结果已经更新，请重新载入再筛选')
            decision=payload.get('decision')
            if decision not in {'keep','reject','unsure','pending'}:
                raise ValueError('筛选状态无效')
            note=str(payload.get('notes','')).strip()[:4000]
            if decision=='reject' and not note:
                raise ValueError('请在备注中填写淘汰原因')
            review_geometry=None
            if old['status'] in {'pending','failed'}:
                _,_,review_geometry,_=self.review_input(row)
                if old['status']=='pending' and not review_geometry.get('review_only'):
                    raise ValueError('这张图尚未生成分割，请先完成分割')
                old={**old,'status':'failed','reviewed':False}
                if review_geometry.get('review_only'):
                    old.update(geometry_review_only=True,review_geometry=review_geometry,
                               segmentation_error=old.get('segmentation_error') or review_geometry['review_error'],
                               stats={**old.get('stats',{}),'valid_depth_ratio':None,
                                      'warnings':list(dict.fromkeys([*old.get('stats',{}).get('warnings',[]),*review_geometry['warnings']]))})
            direction=payload.get('head_side',old.get('head_side','unknown'))
            if direction not in {'left','right','up','down','unknown'}:
                raise ValueError('头侧方向无效')
            meta={**old,'decision':decision,'notes':note,'head_side':direction,'revision':old.get('revision',0)+1,
                  'decision_at':stamp()}
            history=list(old.get('decision_history',[]))
            history.append({'at':meta['decision_at'],'decision':decision,'notes':note})
            meta['decision_history']=history
            atomic_json(self.dest(row)/'segmentation.json',meta)
            return meta


def make_handler(workspace, token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if args and str(args[0]).startswith('POST'):
                super().log_message(fmt, *args)

        def send(self, body, mime='application/json', status=200):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                url = urlparse(self.path)
                q = parse_qs(url.query)
                if url.path == '/':
                    page = (FRONTEND_DIR/'index.html').read_text(encoding='utf-8').replace('__TOKEN__', token)
                    self.send(page.encode(), 'text/html; charset=utf-8')
                elif url.path in {'/editor.js','/workflow.js','/styles.css'}:
                    resources = {
                        '/editor.js': ('js/editor.js', 'text/javascript; charset=utf-8'),
                        '/workflow.js': ('js/workflow.js', 'text/javascript; charset=utf-8'),
                        '/styles.css': ('css/styles.css', 'text/css; charset=utf-8'),
                    }
                    relative, mime = resources[url.path]
                    self.send((FRONTEND_DIR/relative).read_bytes(), mime)
                elif url.path == '/api/captures':
                    self.send(workspace.listing())
                elif url.path == '/api/job':
                    with workspace.lock:
                        self.send({'job':workspace.job,'export_job':workspace.export_job})
                elif url.path in {'/api/frame','/api/image','/api/review.csv'}:
                    with workspace.lock:
                        dataset=workspace.require_dataset(q.get('dataset_id',[''])[0])
                        if url.path=='/api/frame':
                            self.send(dataset.detail(q['id'][0]))
                        elif url.path=='/api/image':
                            self.send(dataset.media(q['id'][0], q['kind'][0]), 'image/png')
                        else:
                            self.send(workspace.csv(dataset.dataset_id),'text/csv; charset=utf-8')
                else:
                    self.send({'error': '页面不存在'}, status=404)
            except (ValueError, KeyError, OSError, TypeError) as e:
                self.send({'error': str(e)}, status=400)

        def do_POST(self):
            try:
                if self.headers.get('X-App-Token') != token:
                    self.send({'error': '请从本机工作台页面操作'}, status=403)
                    return
                origin = self.headers.get('Origin')
                if origin and origin != f'http://127.0.0.1:{self.server.server_port}':
                    self.send({'error': '不支持跨站请求'}, status=403)
                    return
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > 3_000_000:
                    raise ValueError('请求大小不合法')
                if not self.headers.get('Content-Type', '').startswith('application/json'):
                    raise ValueError('需要 JSON 请求')
                payload = json.loads(self.rfile.read(length))
                if self.path=='/api/directories':
                    self.send(workspace.directories(payload.get('path')))
                elif self.path=='/api/choose_directory':
                    from .native_picker import choose_directory
                    self.send(choose_directory(payload.get('path'),payload.get('title','选择文件夹')))
                elif self.path=='/api/export':
                    self.send(workspace.start_export(payload))
                elif self.path=='/api/scan':
                    self.send(workspace.scan(payload.get('source'),payload.get('input_mode','infrared')))
                elif self.path=='/api/open_results':
                    self.send(workspace.open_results(payload.get('output'),payload.get('source_override')))
                elif self.path=='/api/batch/start':
                    self.send(workspace.start(payload))
                elif self.path=='/api/batch/stop':
                    with workspace.lock:
                        if not workspace.job or payload.get('job_id')!=workspace.job['id']:
                            raise ValueError('任务已经切换，请刷新页面')
                        self.send({'job':workspace.stop()})
                elif self.path in {'/api/save','/api/generate','/api/sam_predict','/api/decide'}:
                    with workspace.lock:
                        workspace._idle()
                        dataset=workspace.require_dataset(payload.get('dataset_id'))
                        if self.path=='/api/save':
                            self.send(dataset.save(payload))
                        elif self.path=='/api/generate':
                            self.send(dataset.generate(payload['id']))
                        elif self.path=='/api/decide':
                            self.send(dataset.decide(payload))
                        else:
                            dataset.sam=workspace.get_model()
                            self.send(dataset.predict_sam(payload))
                else:
                    self.send({'error': '接口不存在'}, status=404)
            except (ValueError, KeyError, OSError, TypeError) as e:
                self.send({'error': str(e)}, status=400)
            except Exception as e:
                self.send({'error':f'操作失败：{e}'},status=500)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--state',type=Path,default=APP_DIR/'.state')
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    from .workspace import Workspace
    workspace=Workspace(args.state,initial_output=args.output)
    if args.source and args.output:
        workspace.open_results(str(args.output),str(args.source))
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(workspace, secrets.token_urlsafe(32)))
    address = f'http://127.0.0.1:{server.server_port}'
    print(f'iToF 躯干分割工作台：{address}\n在浏览器选择原始目录，或打开已有成果目录。', flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n分割工作台已停止；已保存进度保留。')
    finally:
        workspace.stop()
        if workspace.worker:
            workspace.worker.join()
        server.server_close()

if __name__ == '__main__':
    main()
