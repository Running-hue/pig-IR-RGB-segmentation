"""Loopback HTTP service for the workbench and its frontend."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
from urllib.parse import parse_qs, urlparse
import webbrowser

from .paths import FRONTEND_DIR, STATE_DIR
from .workspace import Workspace
from .sessions import WorkspaceSessions
from .protocol import WORKSPACE_PROTOCOL

STATIC_ASSETS = {
    '/css/styles.css': 'text/css; charset=utf-8',
    '/js/editor.js': 'text/javascript; charset=utf-8',
    '/js/workflow.js': 'text/javascript; charset=utf-8',
}


class WorkbenchHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # Windows SO_REUSEADDR permits a second live server on the same port.
        # Require exclusive ownership so a successful launch is unambiguous.
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.allow_reuse_address = False
            self.allow_reuse_port = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_handler(workspace, token, *, initial_output=None):
    sessions = WorkspaceSessions(workspace, initial_output=initial_output)

    class Handler(BaseHTTPRequestHandler):
        workspace_sessions = sessions

        def request_workspace(self, query=None):
            session_id = self.headers.get('X-Workspace-Id')
            if session_id is None and query is not None:
                session_id = query.get('workspace_id', [None])[0]
            return sessions.get(session_id)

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
                    page = ((FRONTEND_DIR / 'index.html').read_text(encoding='utf-8')
                            .replace('__TOKEN__', token)
                            .replace('__WORKSPACE_PROTOCOL__', WORKSPACE_PROTOCOL))
                    self.send(page.encode(), 'text/html; charset=utf-8')
                elif url.path == '/api/status':
                    self.send({'workspace_protocol': WORKSPACE_PROTOCOL})
                elif url.path in STATIC_ASSETS:
                    asset = FRONTEND_DIR / url.path[1:]
                    self.send(asset.read_bytes(), STATIC_ASSETS[url.path])
                elif url.path == '/api/captures':
                    workspace = self.request_workspace(q)
                    self.send(workspace.listing())
                elif url.path == '/api/job':
                    workspace = self.request_workspace(q)
                    with workspace.lock:
                        self.send({'job':workspace.job,'export_job':workspace.export_job})
                elif url.path in {'/api/frame','/api/image','/api/review.csv'}:
                    workspace = self.request_workspace(q)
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
                workspace = self.request_workspace()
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
                elif self.path=='/api/batch/retry':
                    self.send(workspace.retry_incomplete(payload))
                elif self.path in {'/api/batch/pause','/api/batch/resume','/api/batch/stop'}:
                    with workspace.lock:
                        if not workspace.job or payload.get('job_id')!=workspace.job['id']:
                            raise ValueError('任务已经切换，请刷新页面')
                        action={'/api/batch/pause':workspace.pause,'/api/batch/resume':workspace.resume,
                                '/api/batch/stop':workspace.stop}[self.path]
                        self.send({'job':action()})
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
                            with workspace.inference_lock:
                                self.send(dataset.predict_sam(payload))
                else:
                    self.send({'error': '接口不存在'}, status=404)
            except (ValueError, KeyError, OSError, TypeError) as e:
                self.send({'error': str(e)}, status=400)
            except Exception as e:
                self.send({'error':f'操作失败：{e}'},status=500)

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--state',type=Path,default=STATE_DIR)
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args(argv)
    workspace=Workspace(args.state,initial_output=args.output)
    if args.source and args.output:
        workspace.open_results(str(args.output),str(args.source))
    handler = make_handler(workspace, secrets.token_urlsafe(32), initial_output=args.output)
    try:
        server = WorkbenchHTTPServer(('127.0.0.1', args.port), handler)
    except OSError as error:
        if error.errno in {98, 48} or getattr(error, 'winerror', None) in {10048, 10013}:
            parser.error(f'端口 {args.port} 已被其他服务占用。请先退出原服务，再重新启动；关闭网页不会退出后台服务。')
        raise
    address = f'http://127.0.0.1:{server.server_port}'
    print(f'iToF 躯干分割工作台：{address}\n在浏览器选择原始目录，或打开已有成果目录。', flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n分割工作台已停止；已保存进度保留。')
    finally:
        handler.workspace_sessions.close()
        server.server_close()
