"""和游戏之间的连接。

文明6 的 Tuner 同一时间只接受一个连接，而且相当脆弱：
- 连接被突然掐断可能让游戏跟着崩溃（civ6-mcp 的作者踩过这个坑）；
- 上一条命令还没处理完就塞新的，它们会排着队在不该执行的时刻执行；
- 输出里混着游戏和模组自己打印的内容，上一条命令迟到的输出也会混进来。

所以这里的规矩是：
1. 一次只发一条，拿到完整结果才发下一条；没等到结果就不再发新的，接着等。
2. 每行输出都带编号：认不出的一律不要，缺了行就当没读到，绝不拿半截数据分析。
3. 退出和出错时都好好关闭：先等没回来的那条，再告诉对方不发了，读到对方也关了为止。
4. 在主菜单时保持同一个连接慢慢等，不反复断开重连。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import struct
import time

from civ_mcp.connection import GameConnection, LuaError
from civ_mcp.lua._helpers import SENTINEL
from civ_mcp.tuner_client import (
    GAMECORE_STATE,
    HEADER_FMT,
    HEADER_SIZE,
    INGAME_STATE,
    TAG_COMMAND,
    TAG_HANDSHAKE,
    find_lua_state,
    pair_lua_states,
)

from civ6_advisor import steplog
from civ6_advisor.guard import BUSY, CORE, CORE_FLAG, MSGS_FLAG, TICK_LUA, CoreBusy, TurnBusy, guard_lua
from civ6_advisor.single import LinkLock

OPEN_TIMEOUT = 5.0
ASK_TIMEOUT = 6.0  # 握手时每一问等多久
QUERY_TIMEOUT = 8.0  # 轮询等多久
READ_TIMEOUT = 25.0  # 一条查询至少等这么久：是玩家的回合、游戏没在加载，慢就多等等
LATE_WAIT = 2.0  # 发新的之前，最多再等上一条这么久
PING_AFTER = 10.0  # 一条发出去这么久没结果：问一声别的，看它是不是已经丢了
ERR_GRACE = 0.4  # 收到报错后等多久，确认是不是我们这条的错
BYE_WAIT = 1.5  # 退出时最多等没回来的那条这么久
HUNG_SECONDS = 12.0  # 退出时有一条发出去这么久还没结果：记下来，下次先不读它
STUCK_SECONDS = 45.0  # 一条发出去这么久还没结果：关掉重连
CORE_WAIT = 12.0  # 游戏核心在忙时最多等多久
MAX_FRAME = 32 * 1024 * 1024  # 比这还大说明对面不是文明6
GAP_MIN, GAP_MAX = 0.03, 0.25  # 两条查询之间让游戏喘口气：和上一条用时一样长，限制在这个范围
MENU_GAP_MIN, MENU_GAP_MAX = 2.5, 10.0  # 在主菜单时多久问一次「进对局了没」
NO_RAW = {"名字", "导出资料库"}  # 几千行、又和局势无关，原文不留

_MARK = re.compile(r"@@(\d+):(\d+)(?:\.0+)?:(.*)", re.S)


class ConnectionLost(ConnectionError):
    """连接断了。during 是断开时正在读的那一项，没有就是空。"""

    def __init__(self, during: str = ""):
        super().__init__("和游戏的连接断开了" + (f"（正在读「{during}」）" if during else ""))
        self.during = during


class NotInGame(ConnectionError):
    """连上了，但还没进对局。"""

    def __init__(self):
        super().__init__("还没进入对局（在主菜单或正在加载）")


class NotCiv(ConnectionError):
    """端口通了，但对面不像文明6。"""


class GameSlow(Exception):
    """上一条还没处理完。连接留着，过会儿接着等。"""


class Incomplete(Exception):
    """输出缺了几行。"""


class Unanswered(Exception):
    """这条命令丢了：后面问的都答了，它还没有结果。多半是执行它的那一局已经关掉（读档、回主菜单）。"""


class WrongState(Exception):
    """换过存档，Lua 环境的编号变了。"""


def fingerprint(code: str) -> str:
    return hashlib.md5(code.encode()).hexdigest()[:8]


def wrap_print(qid: int) -> str:
    """把这段代码里的 print 换成带编号的版本。是 local 的，只影响这一次执行。"""
    return ('local print = (function(raw, n) return function(s) n = n + 1 '
            f'raw("@@{qid}:" .. n .. ":" .. tostring(s)) end end)(print, 0) ')


class _Out:
    """发出去还没有结果的一条。"""

    __slots__ = ("kind", "id", "label", "want", "fut", "lines", "sent_at", "pinged")

    def __init__(self, kind: str, qid: int = 0, label: str = "", want: str = ""):
        self.kind, self.id, self.label, self.want = kind, qid, label, want
        self.fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.lines: dict[int, str] = {}
        self.sent_at = time.monotonic()
        self.pinged = False

    def done(self, result) -> None:
        if not self.fut.done():
            self.fut.set_result(result)

    def fail(self, exc: Exception) -> None:
        if not self.fut.done():
            self.fut.set_exception(exc)
            self.fut.exception()  # 等它的人可能已经走了（被打断），取一下免得报警告


class GameLink(GameConnection):
    """接口和 civ6-mcp 的 GameConnection 一样，可以直接交给它的 GameState 用。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 4318, lock: LinkLock | None = None):
        super().__init__(host, port)
        self._single = lock if lock is not None else LinkLock(port)
        self._read_task: asyncio.Task | None = None
        self._out: _Out | None = None
        self._qid = 0
        self._free_at = 0.0  # 这个时间之后才发下一条
        self.last_cost = 0.0  # 上一条从发出到收全用了几秒
        self._ask_again_at = 0.0
        self._menu_gap = MENU_GAP_MIN
        self.states_stale = False  # 换了存档，Lua 环境要重新找
        self._check_names = True  # 核对回复是不是来自要问的那个环境
        self._core_waits = 0  # 连续几次等到头游戏还说自己在忙
        self.flags: set[str] = set()  # 确认好用的忙碌标志，见 guard.py
        self.trust_flags = True
        self.foreign = self.stale = 0  # 丢掉了多少行别人的 / 迟到的输出（写进诊断报告）
        self.identity = ""  # 游戏的自我介绍，断开以后还留着
        self.losses = 0  # 断过几次
        self.lost_reads: list[str] = []  # 读到一半断开的是哪几项
        self.samples: dict[str, list[str]] = {}  # 每一项最近读到的头几行，写进诊断报告
        self.raw: dict[str, tuple[str, list[str]]] = {}  # 每条查询最近一次的全部原文：代码的指纹 → (哪一项, 输出)，写进运行记录

    # ------------------------------------------------------------ 收

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        """一直在收，保证消息边界不会错位，游戏那边也不会因为没人读而卡住。"""
        try:
            while True:
                length, _tag = struct.unpack(HEADER_FMT, await reader.readexactly(HEADER_SIZE))
                if length > MAX_FRAME:
                    raise NotCiv(f"端口 {self.port} 上的程序不像文明6")
                data = await reader.readexactly(length)
                self._on_message(data.rstrip(b"\x00").decode("utf-8", errors="replace"))
        except (asyncio.IncompleteReadError, OSError, NotCiv) as e:
            if reader is self._reader:
                self._on_lost(e if isinstance(e, NotCiv) else None)

    def _on_message(self, payload: str) -> None:
        out = self._out
        if payload.startswith("O"):
            m = _MARK.search(payload)
            if m is None:
                self.foreign += 1
                return
            if out is None or out.kind != "cmd" or int(m[1]) != out.id:
                self.stale += 1
                return
            name = payload[1:m.start()].strip("\x00 ").rstrip(": ")
            if name and self._check_names and name != out.want and name in self.lua_states.values():
                out.fail(WrongState(name))
                return
            n, text = int(m[2]), m[3]
            if text.strip() != SENTINEL:
                out.lines[n] = text
            elif len(out.lines) == n - 1:
                out.done([out.lines[i] for i in sorted(out.lines)])
            else:
                out.fail(Incomplete(f"应该有 {n - 1} 行，只收到 {len(out.lines)} 行"))
        elif payload.startswith("ERR:"):
            if out is not None and out.kind == "cmd":
                # 游戏自己的脚本或模组也会报错。我们这条要是没事，结果马上就到；等一下还没来，才是我们的错
                err = LuaError(" ".join(payload[4:].split())[:300])
                asyncio.get_running_loop().call_later(ERR_GRACE, out.fail, err)
        elif payload.strip() and out is not None:
            if out.kind != "cmd":
                out.done(payload)
            elif out.pinged:  # 游戏按顺序处理：后问的都答了，说明这条不会有结果了
                self._take_states(payload)
                out.fail(Unanswered("读档或回主菜单时，正在读的那条丢了"))
        # 剩下的是每条命令后面的空回执，不用管

    def _on_lost(self, why: Exception | None = None) -> None:
        """对面关了连接，或者连接坏了。"""
        out, self._out = self._out, None
        during = out.label if out is not None and out.kind == "cmd" and not out.fut.done() else ""
        self.losses += 1
        if during:
            self.lost_reads.append(steplog.group(during))
        self._reset()
        if out is not None:
            out.fail(why or ConnectionLost(during))
        steplog.note(str(why or ConnectionLost(during)))

    def _reset(self) -> None:
        w, self._writer, self._reader = self._writer, None, None
        if w is not None:
            w.close()
        self.app_identity = None
        self.lua_states = {}
        self.gamecore_index = self.ingame_index = None
        self.states_stale = False
        self._ask_again_at, self._menu_gap = 0.0, MENU_GAP_MIN
        self._single.release()

    # ------------------------------------------------------------ 发

    async def _send(self, out: _Out, tag: int, payload: str) -> None:
        if self._writer is None:  # 等的这一会儿里断开了
            raise ConnectionLost
        self._out = out
        await self._write(tag, payload)

    async def _write(self, tag: int, payload: str) -> None:
        w = self._writer
        data = payload.encode("utf-8") + b"\x00"
        try:
            w.write(struct.pack(HEADER_FMT, len(data), tag) + data)
            await w.drain()
        except OSError:
            if self._writer is w:
                self._on_lost()

    async def _wait(self, out: _Out, timeout: float):
        """等结果。到时间还没有就抛 GameSlow，但这条仍算「没处理完」，之后不会再发新的。"""
        await asyncio.wait({out.fut}, timeout=timeout)
        if not out.fut.done():
            raise GameSlow(f"游戏 {time.monotonic() - out.sent_at:.0f} 秒没有回应，可能正在加载或处理别的事")
        now = time.monotonic()
        self.last_cost = now - out.sent_at
        self._free_at = now + min(GAP_MAX, max(GAP_MIN, self.last_cost))
        if self._out is out:
            self._out = None
        return out.fut.result()

    async def _clear_out(self) -> None:
        """上一条还没回来就再等等；实在等不到，关掉重来。"""
        out = self._out
        if out is None:
            return
        if not out.fut.done() and out.want == INGAME_STATE and not out.pinged and time.monotonic() - out.sent_at > PING_AFTER:
            out.pinged = True
            await self._write(TAG_HANDSHAKE, "LSQ:")  # 只是问有哪些环境，不执行任何代码
        await asyncio.wait({out.fut}, timeout=LATE_WAIT)
        if out.fut.done():  # 迟到的结果没人要了
            if self._out is out:
                self._out = None
            return
        waited = time.monotonic() - out.sent_at
        if waited < STUCK_SECONDS:
            raise GameSlow(f"游戏 {waited:.0f} 秒没有回应，可能正在加载或处理别的事")
        await self._bye()
        raise ConnectionLost(out.label)

    async def _ask(self, what: str) -> str:
        """握手用的问答（APP: 问是谁，LSQ: 问有哪些 Lua 环境）。"""
        out = self._out
        if out is None or out.kind != what:  # 同一问已经发过、还没回：接着等，不重复发
            await self._clear_out()
            out = _Out(what)
            await self._send(out, TAG_HANDSHAKE, what)
        elif time.monotonic() - out.sent_at > STUCK_SECONDS:
            await self._clear_out()
        return await self._wait(out, ASK_TIMEOUT)

    # ------------------------------------------------------------ 连接

    async def connect(self) -> None:
        self._single.acquire()  # 另一个军师正连着就直接报错，不去抢
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), OPEN_TIMEOUT)
        except (asyncio.TimeoutError, OSError) as e:
            self._single.release()
            raise ConnectionError(f"连不上文明6（{self.host}:{self.port}）") from e
        self._read_task = asyncio.ensure_future(self._read_loop(self._reader))

    async def ensure_connected(self) -> None:
        if not self.is_connected:
            await self.connect()
        if self.app_identity is None:
            self.app_identity = self.identity = await self._ask("APP:")

    async def refresh_states(self) -> None:
        """重新问一遍有哪些 Lua 环境。进对局、换存档以后编号会变。"""
        self._take_states(await self._ask("LSQ:"))
        if not self.lua_states and "civ" not in (self.app_identity or "").lower():
            await self._bye()
            raise NotCiv(f"端口 {self.port} 被别的程序占用了，不是文明6")

    def _take_states(self, raw: str) -> None:
        toks = [t.strip() for t in raw.split("\x00") if t.strip()]
        if len(toks) <= 1:
            toks = [t.strip() for t in raw.split("\n") if t.strip()]
        self.lua_states = pair_lua_states(toks)
        self.gamecore_index = find_lua_state(self.lua_states, GAMECORE_STATE)
        self.ingame_index = find_lua_state(self.lua_states, INGAME_STATE)
        self.states_stale = False

    async def _index(self, state: str) -> int:
        await self.ensure_connected()
        idx = self.ingame_index if state == INGAME_STATE else self.gamecore_index
        if idx is None or self.states_stale:
            if self.lua_states and time.monotonic() < self._ask_again_at:
                raise NotInGame
            await self.refresh_states()
            idx = self.ingame_index if state == INGAME_STATE else self.gamecore_index
            if idx is None:  # 还在主菜单：慢慢问，越问越慢
                self._ask_again_at = time.monotonic() + self._menu_gap
                self._menu_gap = min(MENU_GAP_MAX, self._menu_gap * 1.5)
                raise NotInGame
            self._ask_again_at, self._menu_gap = 0.0, MENU_GAP_MIN
        return idx

    async def disconnect(self) -> None:
        """正常断开。拿着锁做：正在告别的时候不能又开始新的一轮。"""
        async with self._lock:
            await self._bye()

    async def _bye(self) -> None:
        """好好告别：等没回来的那条 → 说「我不发了」→ 读到对方也关了 → 关。全程最多两秒多。"""
        w, task, out = self._writer, self._read_task, self._out
        if w is None:
            self._single.release()
            return
        if out is not None and not out.fut.done():
            await asyncio.wait({out.fut}, timeout=BYE_WAIT)
        if self._writer is w and not w.is_closing():
            self._reader = None  # 接下来对方关连接是正常的，不算断开
            try:
                w.write_eof()
            except (OSError, NotImplementedError):
                pass
            if task is not None:
                await asyncio.wait({task}, timeout=0.5)
        out, self._out = self._out, None
        if out is not None and out.kind == "cmd" and not out.fut.done() and time.monotonic() - out.sent_at > HUNG_SECONDS:
            self.lost_reads.append(steplog.group(out.label))  # 游戏卡在这一项上了（多半是已经崩溃、停在报错窗口）
        if self._writer is w:
            self._reset()
        if task is not None and not task.done():
            task.cancel()
        if out is not None:
            out.fail(ConnectionLost(out.label))
        try:
            await asyncio.wait_for(w.wait_closed(), 0.5)
        except (asyncio.TimeoutError, OSError):
            pass
        self._read_task = None

    # ------------------------------------------------------------ 执行

    async def _exec(self, state: str, body: str, timeout: float, label: str) -> list[str]:
        """执行一段 Lua，返回它打印的全部行。"""
        for tried in range(3):
            await self._clear_out()  # 可能顺便发现环境编号变了，所以放在取编号之前
            idx = await self._index(state)
            wait = self._free_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._qid += 1
            out = _Out("cmd", self._qid, label, state)
            await self._send(out, TAG_COMMAND, f"CMD:{idx}:{wrap_print(out.id)}{body}")
            try:
                return await self._wait(out, timeout)
            except WrongState:
                self.states_stale = True
                if tried == 1:  # 重新找过编号还是对不上：是名字的写法和我们想的不一样，不再核对
                    self._check_names = False
            except Incomplete:  # 全是只读查询，重来一次没有副作用
                if tried:
                    raise
        raise NotInGame

    async def _guarded(self, state: str, code: str, timeout: float, label: str) -> list[str]:
        """先确认轮到玩家、游戏不在忙，再读。游戏忙就等一会儿。"""
        deadline = time.monotonic() + CORE_WAIT
        while True:
            flags = sorted(self.flags) if state == INGAME_STATE else ()
            lines = await self._exec(state, guard_lua(flags) + code, max(timeout, READ_TIMEOUT), label)
            head = lines[0].strip() if lines else ""
            if head == BUSY:
                raise TurnBusy
            if head != CORE:
                self._core_waits = 0
                return lines
            if time.monotonic() > deadline:
                self._core_waits += 1
                if self._core_waits >= 2:  # 总是等到头还在忙：这个标志信不过，不能因此一直读不到
                    self.flags.clear()
                    self.trust_flags = False
                    steplog.note("游戏一直说自己在忙，不再看这个标志")
                raise CoreBusy
            await asyncio.sleep(0.25)

    async def _query(self, state: str, code: str, timeout: float) -> list[str]:
        label = steplog.label_of(code)
        async with self._lock:
            with steplog.timed(label) as rec:
                lines = await self._guarded(state, code, timeout, label)
                rec.lines, rec.ms = len(lines), 1000 * self.last_cost
        self.samples[steplog.group(label)] = [ln[:240] for ln in lines[:4]]
        if label not in NO_RAW:
            key = fingerprint(code)
            self.raw.pop(key, None)  # 重新放到最后：越靠后越新
            self.raw[key] = (label, lines)
        return lines

    async def quiet(self, code: str, label: str) -> list[str]:
        """几秒一次的小查询：照样检查回合，但不记进步骤日志。"""
        async with self._lock:
            return await self._guarded(INGAME_STATE, code, 0.0, label)

    async def execute_read(self, lua_code: str, timeout: float = 5.0) -> list[str]:
        return await self._query(GAMECORE_STATE, lua_code, timeout)

    async def execute_write(self, lua_code: str, timeout: float = 5.0) -> list[str]:
        """名字沿用上游：在界面环境（InGame）里执行。军师只在这里读数据。"""
        return await self._query(INGAME_STATE, lua_code, timeout)

    async def execute_in_state(self, state_index: int, lua_code: str, timeout: float = 5.0) -> list[str]:
        raise NotImplementedError("军师只在对局的两个环境里读数据")

    async def tick_lines(self) -> list[str]:
        """轮询用的最小查询，不加回合检查，也不记进步骤日志。"""
        async with self._lock:
            return await self._exec(INGAME_STATE, TICK_LUA, QUERY_TIMEOUT, "回合")

    def saw(self, core: int, msgs: int) -> None:
        """轮询里亲眼见到「不忙」，这个标志才算好用。"""
        if not self.trust_flags:
            return
        if core == 0:
            self.flags.add(CORE_FLAG)
        if msgs == 0:
            self.flags.add(MSGS_FLAG)
