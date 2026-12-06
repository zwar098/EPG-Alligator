"""Live progress of background work, for the activity indicator in the web UI.

Jobs wrap their work in `track()`. Code further down (downloads, parsing, the build loop) calls
`update()` to report its stage and how far along it is, without having to know which job it
belongs to: the current task is remembered per thread. Everything lives in memory; it only
describes what this process is doing right now and did recently.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass

_lock = threading.Lock()
_ids = itertools.count(1)
_running: dict[str, "Task"] = {}
_recent: deque["Task"] = deque(maxlen=25)
_local = threading.local()


@dataclass
class Task:
    id: int
    key: str  # stable name, e.g. "build" or "refresh-source-3"
    label: str  # what the user sees, e.g. "Downloading EPGenius"
    started_at: float
    parent: str | None = None  # key of the task this is part of
    stage: str = ""  # e.g. "Downloading", "Reading", "Merging channels"
    done: float | None = None
    total: float | None = None
    unit: str = ""  # "bytes", "channels", "sources" or ""
    finished_at: float | None = None
    ok: bool | None = None
    message: str | None = None
    warnings: int = 0


def _current_key() -> str | None:
    stack = getattr(_local, "stack", None)
    return stack[-1] if stack else None


@contextmanager
def track(key: str, label: str, parent: str | None = None) -> Iterator[Task]:
    """Mark `key` as running for the duration of the block. A task with the same key that is
    already running (two threads) keeps its entry; the second one is tracked under a suffix."""
    with _lock:
        if key in _running:
            key = f"{key}#{next(_ids)}"
        task = Task(id=next(_ids), key=key, label=label, started_at=time.time(), parent=parent)
        _running[key] = task
    stack = getattr(_local, "stack", None)
    if stack is None:
        stack = _local.stack = []
    stack.append(key)
    try:
        yield task
    except BaseException as exc:
        if task.ok is None:
            task.ok, task.message = False, str(exc)[:300] or type(exc).__name__
        raise
    finally:
        stack.pop()
        with _lock:
            _running.pop(key, None)
            task.finished_at = time.time()
            if task.ok is None:
                task.ok = True
            _recent.appendleft(task)


def update(stage: str | None = None, done: float | None = None, total: float | None = None,
           unit: str | None = None, key: str | None = None) -> None:
    """Report progress for `key`, or for the task this thread is running."""
    key = key or _current_key()
    with _lock:
        task = _running.get(key) if key else None
        if task is None:
            return
        if stage is not None and stage != task.stage:
            task.stage, task.done, task.total, task.unit = stage, None, None, ""
        if done is not None:
            task.done = done
        if total is not None:
            task.total = total
        if unit is not None:
            task.unit = unit


def set_result(ok: bool | None = None, message: str | None = None, warnings: int | None = None,
               key: str | None = None) -> None:
    """Record how the current task ended, before it finishes."""
    key = key or _current_key()
    with _lock:
        task = _running.get(key) if key else None
        if task is None:
            return
        if ok is not None:
            task.ok = ok
        if message is not None:
            task.message = message[:300]
        if warnings is not None:
            task.warnings = warnings


def snapshot() -> dict:
    with _lock:
        running = sorted(_running.values(), key=lambda t: t.started_at)
        return {"running": [asdict(t) for t in running], "recent": [asdict(t) for t in _recent]}


def reset() -> None:
    """For tests."""
    with _lock:
        _running.clear()
        _recent.clear()
