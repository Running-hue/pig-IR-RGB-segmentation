"""Independent browser workspaces with a shared, serialized SAM model."""
from __future__ import annotations

import re
import threading

from .core import atomic_json
from .workspace import Workspace


class WorkspaceSessions:
    def __init__(self, default, initial_output=None):
        self.default = default
        self.root = default.state_dir / 'sessions'
        self.workspaces = {}
        self.lock = threading.RLock()
        # Migrate the old single-window settings once, into the first window.
        self.migrate_legacy = not self.root.exists()
        self.initial_output = initial_output

    def get(self, session_id=None):
        if session_id is None:
            return self.default  # Preserve the command-line / legacy API.
        if not re.fullmatch(r'[a-zA-Z0-9_-]{16,80}', session_id):
            raise ValueError('窗口会话无效，请刷新页面')
        with self.lock:
            if session_id not in self.workspaces:
                state_dir = self.root / session_id
                state_dir.mkdir(parents=True, exist_ok=True)
                if self.migrate_legacy or self.initial_output is not None:
                    atomic_json(state_dir / 'settings.json', self.default.settings)
                    self.migrate_legacy = False
                workspace = Workspace(state_dir, initial_output=self.initial_output,
                                      model_factory=self.default.get_model,
                                      processor=self.default.processor)
                self.initial_output = None
                workspace.inference_lock = self.default.inference_lock
                workspace.output_lock = self.default.output_lock
                self.workspaces[session_id] = workspace
            return self.workspaces[session_id]

    def close(self):
        with self.lock:
            workspaces = [self.default, *self.workspaces.values()]
        for workspace in workspaces:
            workspace.stop()
        for workspace in workspaces:
            for worker in (workspace.worker, workspace.export_worker):
                if worker:
                    worker.join()
