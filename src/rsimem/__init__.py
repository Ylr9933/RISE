"""RSIMem experiment instrumentation."""

from __future__ import annotations

import sys
import threading
import types

__version__ = "0.1.0"


def _ensure_posix_fcntl_compat() -> None:
    """Provide a thread-safe ``fcntl.flock`` fallback on Windows so RSIMem imports cleanly."""
    if "fcntl" in sys.modules:
        return
    try:
        import fcntl  # noqa: F401
        return
    except ImportError:
        pass
    shim = types.ModuleType("fcntl")
    shim.LOCK_SH = 1  # type: ignore[attr-defined]
    shim.LOCK_EX = 2  # type: ignore[attr-defined]
    shim.LOCK_NB = 4  # type: ignore[attr-defined]
    shim.LOCK_UN = 8  # type: ignore[attr-defined]
    locks: dict[int, threading.RLock] = {}
    guard = threading.Lock()

    def _flock(fd: int, op: int) -> None:
        with guard:
            lock = locks.setdefault(fd, threading.RLock())
        if op & 8:
            try:
                lock.release()
            except RuntimeError:
                pass
        else:
            lock.acquire()

    shim.flock = _flock  # type: ignore[attr-defined]
    sys.modules["fcntl"] = shim


_ensure_posix_fcntl_compat()
