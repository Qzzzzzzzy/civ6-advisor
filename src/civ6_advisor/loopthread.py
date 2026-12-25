"""让事件循环一直在自己的线程里跑。

游戏随时可能往连接里写东西（模组打印的日志、上一条命令的回执）。以前只在每 3 秒轮询一次的那一小会儿才收，
其余时间全堵在缓冲区里；现在一直收着。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading


class LoopThread:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._fut: concurrent.futures.Future | None = None
        self._thread = threading.Thread(target=self._main, name="civ6-link", daemon=True)
        self._thread.start()

    def _main(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            left = asyncio.all_tasks(self.loop)
            for t in left:
                t.cancel()
            if left:
                self.loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))
            self.loop.close()

    def run(self, coro):
        """在循环里跑一个协程，等它的结果。被 cancel() 打断时抛 concurrent.futures.CancelledError。"""
        self._fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return self._fut.result()
        finally:
            self._fut = None

    def cancel(self) -> None:
        """从别的线程打断正在跑的那个（退出时用，不用等整轮读完）。"""
        fut = self._fut
        if fut is not None:
            fut.cancel()

    def close(self) -> None:
        if self._thread.is_alive():
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(2)
