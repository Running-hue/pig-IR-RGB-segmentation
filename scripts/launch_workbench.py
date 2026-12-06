"""Open a compatible workbench, or clearly report an older process on the port."""
from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
import webbrowser

from backend.protocol import WORKSPACE_PROTOCOL


def read_json(address):
    with urlopen(address, timeout=3) as response:
        return json.load(response)


def inspect_service(address):
    try:
        status = read_json(address + '/api/status')
    except HTTPError as error:
        error.close()
        status = {}
    except URLError as error:
        if isinstance(error.reason, ConnectionRefusedError):
            return None
        raise
    if isinstance(status, dict) and status.get('workspace_protocol') == WORKSPACE_PROTOCOL:
        return {'compatible': True}
    data = read_json(address + '/api/captures')
    if not isinstance(data, dict) or not isinstance(data.get('frames'), list):
        raise ValueError('端口已被其他服务占用，请关闭该服务或使用其他端口')
    return {'compatible': False, 'job': data.get('job')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args(argv)
    address = f'http://127.0.0.1:{args.port}'
    try:
        service = inspect_service(address)
    except (OSError, ValueError) as error:
        print(f'无法检查工作台服务：{error}', flush=True)
        return 2
    if service is None:
        from backend.app import main as run_workbench
        run_workbench(['--port', str(args.port), *(['--open'] if args.open else [])])
        return 0
    if service['compatible']:
        print(f'已打开正在运行的多窗口工作台：{address}（未重启服务）', flush=True)
        if args.open:
            webbrowser.open(address)
        return 0
    print(f'旧版工作台仍占用端口 {args.port}，本次没有重启后端。', flush=True)
    job = service.get('job')
    if job and job.get('status') in {'running', 'pausing', 'paused', 'stopping'}:
        print(f"当前任务：{job.get('done', 0)} / {job.get('total', '?')}，状态：{job['status']}。任务继续保留。", flush=True)
    print('请先完成或停止当前任务，在原服务终端按 Ctrl+C 退出，再重新运行启动器并刷新所有页面。', flush=True)
    print('页面脚本更新不代表 Python 后端已重启；旧版服务仍会让多个窗口显示同一个任务。', flush=True)
    if args.open:
        webbrowser.open(address)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
