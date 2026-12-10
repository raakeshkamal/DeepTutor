"""Process identity for local recovery when leases live in another process."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import psutil

_LOCK_FD: int | None = None
_LOCK_PATH: Path | None = None


def _worker_lock_path(pid: int, born: float) -> Path | None:
    try:
        from deeptutor.runtime.home import get_runtime_home

        return get_runtime_home() / "run" / "workers" / f"{pid}-{born:.6f}.lock"
    except Exception:
        return None


def _hold_worker_lock(pid: int, born: float) -> None:
    """Hold this worker's flock for the process lifetime.

    The operating system releases the lock when the process dies, so a later
    recovery pass can tell a live worker from a dead one by trying the lock.
    """
    global _LOCK_FD, _LOCK_PATH
    path = _worker_lock_path(pid, born)
    if path is None or path == _LOCK_PATH:
        return
    try:
        import fcntl

        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return
        _LOCK_FD = fd
        _LOCK_PATH = path
    except Exception:
        return


def _lock_is_held(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        import fcntl

        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return False
    finally:
        os.close(fd)


def _process_may_be_alive(pid: int, born: float | None, created_at: object) -> bool:
    try:
        process = psutil.Process(pid)
        actual = process.create_time()
        if born is not None and actual != born:
            return False
        if born is None and actual > float(created_at or 0):
            return False
        return process.is_running() and process.status() not in {
            psutil.STATUS_ZOMBIE,
            psutil.STATUS_DEAD,
        }
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def new_worker_id() -> str:
    # Creation time distinguishes a restarted worker from an unrelated reused PID.
    # The hostname plays no part: a renamed host must not strand its turns.
    born = psutil.Process().create_time()
    pid = os.getpid()
    _hold_worker_lock(pid, born)
    return f"local:{pid}:{uuid.uuid4().hex[:8]}:{born}"


def owner_process_may_be_alive(turn: dict) -> bool:
    """Whether the worker that owns a turn may still be alive.

    Current ids are ``local:pid:nonce:born`` and carry a flock file under the
    runtime home, so liveness follows the lock, never the hostname. Legacy
    ids are ``host:pid:nonce[:born]``: a foreign hostname is no longer proof
    of life, because a renamed host is the same local worker pool.
    """
    parts = str(turn.get("owner_id") or "").split(":")
    if len(parts) not in {3, 4}:
        return False
    scope, raw_pid, _nonce = parts[:3]
    try:
        pid = int(raw_pid)
        if pid <= 0:
            return False
        born = float(parts[3]) if len(parts) == 4 else None
    except ValueError:
        return False
    if scope == "local" and born is not None:
        path = _worker_lock_path(pid, born)
        if path is not None and path.exists():
            return _lock_is_held(path)
        return _process_may_be_alive(pid, born, turn.get("created_at"))
    if born is not None:
        path = _worker_lock_path(pid, born)
        if path is not None and path.exists():
            return _lock_is_held(path)
        if scope != "local":
            import socket

            if scope != socket.gethostname():
                return False
    elif scope != "local":
        import socket

        if scope != socket.gethostname():
            return False
    return _process_may_be_alive(pid, born, turn.get("created_at"))
