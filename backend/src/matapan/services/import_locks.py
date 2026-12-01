"""Serialize same-process commits for one import batch before SQLite writes."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock, RLock

_registry_guard = Lock()
_locks: dict[str, tuple[RLock, int]] = {}


@contextmanager
def import_batch_lock(batch_id: str) -> Iterator[None]:
    with _registry_guard:
        lock, users = _locks.get(batch_id, (RLock(), 0))
        _locks[batch_id] = (lock, users + 1)
    lock.acquire()
    try:
        yield
    finally:
        lock.release()
        with _registry_guard:
            current_lock, users = _locks[batch_id]
            if users == 1:
                del _locks[batch_id]
            else:
                _locks[batch_id] = (current_lock, users - 1)
