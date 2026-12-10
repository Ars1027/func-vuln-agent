"""Nonblocking process locks, released by the operating system on process exit."""

import os
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from app.schemas.ports import IntegrationError


@contextmanager
def exclusive_lock(path):
    # Keep the lock file in place: unlinking it could let another process lock a new inode.
    with Path(path).open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise IntegrationError(
                "rag_condition_busy", "该任务或导出目标正在被其他进程处理。"
            ) from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def batch_locked(function):
    @wraps(function)
    def wrapped(directory, *args, **kwargs):
        directory = Path(directory)
        if not directory.is_dir():
            raise IntegrationError("rag_condition_input", "条件任务目录不存在。")
        with exclusive_lock(directory / ".conditions.lock"):
            return function(directory, *args, **kwargs)

    return wrapped
