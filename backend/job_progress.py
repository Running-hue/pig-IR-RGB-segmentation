"""Durable progress checkpoints when a sync client locks the main JSON file."""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import time

from .core import atomic_json

CHECKPOINT_DIRECTORY = '.batch_progress'
CHECKPOINT_TIME = '_checkpoint_ns'


def checkpoint_paths(output):
    directory = Path(output) / CHECKPOINT_DIRECTORY
    if directory.is_symlink():
        raise ValueError('任务进度目录不能是符号链接')
    return sorted(directory.glob('[0-9]*.json'), reverse=True)


def save_job(output, job):
    output = Path(output)
    saved = {**job, CHECKPOINT_TIME: time.time_ns()}
    try:
        # A busy sync client may retain a handle for many seconds. A fresh
        # checkpoint needs no replacement, so do not wait on that handle.
        atomic_json(output / 'batch_job.json', saved, replace_attempts=3)
        keep = 0
    except PermissionError:
        directory = output / CHECKPOINT_DIRECTORY
        if directory.is_symlink():
            raise ValueError('任务进度目录不能是符号链接')
        checkpoint = directory / f'{saved[CHECKPOINT_TIME]:020d}-{secrets.token_hex(6)}.json'
        atomic_json(checkpoint, saved)
        keep = 2
    # Cleanup is best effort: the sync client can also hold older checkpoints.
    # Always finish the new checkpoint before removing any previous version.
    for path in checkpoint_paths(output)[keep:]:
        try:
            path.unlink()
        except OSError:
            pass


def load_job(output):
    output = Path(output)
    primary = output / 'batch_job.json'
    candidates = [primary, *checkpoint_paths(output)]
    latest = None
    latest_time = -1
    primary_error = None
    for path in candidates:
        try:
            if path.is_symlink():
                raise ValueError('任务进度文件不能是符号链接')
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('任务进度格式无效')
            saved_at = data.get(CHECKPOINT_TIME, path.stat().st_mtime_ns)
            if not isinstance(saved_at, int):
                raise ValueError('任务进度时间无效')
            if saved_at > latest_time:
                latest, latest_time = data, saved_at
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as error:
            if path == primary:
                primary_error = error
    if latest is not None:
        latest.pop(CHECKPOINT_TIME, None)
    elif primary_error is not None:
        raise primary_error
    return latest
