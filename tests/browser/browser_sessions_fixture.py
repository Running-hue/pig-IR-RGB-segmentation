"""Temporary synthetic server for multi-window browser tests (no real SAM)."""
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from backend.app import make_handler
from backend.core import Image, np, write_draft
from backend.workspace import Workspace


def main():
    with tempfile.TemporaryDirectory(prefix='window-sessions-') as temp:
        root = Path(temp).resolve()
        source = root / 'raw'
        parent = root / 'results'
        parent.mkdir()
        for index in range(8):
            folder = source / 'pig_7' / f'capture_{index}'
            folder.mkdir(parents=True)
            y, x = np.indices((120, 160))
            ir = np.where(((x-90)/55)**2+((y-58)/27)**2 < 1, 1000, 20).astype(np.uint16)
            np.save(folder / 'infrared.npy', ir)
            np.save(folder / 'depth_mm.npy', np.full(ir.shape, 900, np.uint16))
            Image.fromarray(ir).save(folder / 'infrared.png')

        def process(row, output, model):
            time.sleep(0.15)
            write_draft(row, output)

        workspace = Workspace(root / 'state', model_factory=object, processor=process)
        persist = Workspace._persist_job
        failed_once = set()

        def persist_with_fault(workspace):
            if (workspace.job and Path(workspace.job['output']).name == 'recover-window'
                    and workspace.job['done'] == 2 and workspace.job['output'] not in failed_once):
                failed_once.add(workspace.job['output'])
                raise PermissionError('test: progress file temporarily locked')
            persist(workspace)
        base_handler = make_handler(workspace, 'test-token')

        class Handler(base_handler):
            def do_GET(self):
                if self.path == '/__test_shutdown':
                    self.send({'ok': True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    super().do_GET()

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            print(json.dumps({'root': str(root), 'url': f'http://127.0.0.1:{server.server_port}'}), flush=True)
            try:
                with patch('backend.sam_backend.ready', return_value=True), \
                        patch.object(Workspace, '_persist_job', persist_with_fault):
                    server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                Handler.workspace_sessions.close()


if __name__ == '__main__':
    main()
