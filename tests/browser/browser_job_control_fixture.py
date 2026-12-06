"""Isolated, synthetic slow batch for pause/resume browser regression."""
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from backend.app import make_handler
from backend.core import Image, np, write_draft
from backend.workspace import Workspace

root=Path(tempfile.mkdtemp(prefix='job-control-browser-')).resolve()
source=root/'raw';parent=root/'results';parent.mkdir()
for i in range(30):
    folder=source/'itof'/'pig_7'/f'capture_{i:02d}';folder.mkdir(parents=True)
    y,x=np.indices((120,160));pig=((x-90)/55)**2+((y-58)/27)**2<1
    ir=np.where(pig,1000,20).astype(np.uint16)
    np.save(folder/'infrared.npy',ir)
    np.save(folder/'depth_mm.npy',np.where(pig,900,2200).astype(np.uint16))
    Image.fromarray(ir).save(folder/'infrared.png')

def process(row,out,model):
    time.sleep(0.4)
    write_draft(row,out)

workspace=Workspace(root/'state',model_factory=object,processor=process)
BaseHandler=make_handler(workspace,'test-token')

class Handler(BaseHandler):
    def do_GET(self):
        if self.path=='/__test_shutdown':
            self.send({'ok':True})
            threading.Thread(target=self.server.shutdown,daemon=True).start()
        else:super().do_GET()

server=ThreadingHTTPServer(('127.0.0.1',8797),Handler)
print(json.dumps({'root':str(root),'source':str(source),'parent':str(parent),'url':'http://127.0.0.1:8797'}),flush=True)
try:
    with patch('backend.sam_backend.ready',return_value=True):server.serve_forever()
except KeyboardInterrupt:pass
finally:
    server.RequestHandlerClass.workspace_sessions.close()
    server.server_close();shutil.rmtree(root)
