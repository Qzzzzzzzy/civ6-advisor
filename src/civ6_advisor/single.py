"""同一时间只让一个军师连游戏。

文明6 的 Tuner 只接受一个连接。悬浮窗和 Claude 桌面版里的军师同时开着、或者悬浮窗开了两个，
就会去抢，抢输的那个还可能把 Tuner 卡死。这里用一个文件锁协调：进程没了，锁由系统自动释放。
"""

from __future__ import annotations

import errno
import os
import sys
from pathlib import Path


class LinkTaken(ConnectionError):
    def __init__(self):
        super().__init__("另一个军师正连着游戏（悬浮窗开了两个，或者 Claude 里的军师也开着）。"
                         "游戏同一时间只接受一个连接，关掉其中一个就行")


class LinkLock:
    def __init__(self, port: int = 4318, folder: Path | None = None):
        self.folder = folder or Path(os.environ.get("CIV6_ADVISOR_HOME", Path.home() / ".civ6-advisor"))
        self.path = self.folder / f"link-{port}.lock"
        self._f = None

    def acquire(self) -> None:
        """拿不到就抛 LinkTaken。已经拿着时无副作用。"""
        if self._f is not None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            f = open(self.path, "a+b")
        except OSError:
            return  # 写不了文件就不协调了，不能因此连不上游戏
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            f.close()
            if e.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK):
                raise LinkTaken from None
            return  # 这个磁盘不支持文件锁：不协调了
        self._f = f

    def release(self) -> None:
        f, self._f = self._f, None
        if f is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        f.close()
