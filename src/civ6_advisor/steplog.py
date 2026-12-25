"""步骤日志：记录军师对游戏的每一次读取（开始/结束/耗时），每行立即写出。

游戏如果在某次读取时崩溃，日志最后一行会停在「→ 某某」而没有「✓」，
下次启动时就能告诉玩家（和开发者）是哪一步出的事。日志文件：~/.civ6-advisor/steps.log

轮询（每几秒问一次第几回合）不记进来，否则几分钟就把日志刷满，真正有用的几行反而看不到。
"""

from __future__ import annotations

import contextvars
import os
import platform
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

DIR = Path(os.environ.get("CIV6_ADVISOR_HOME", Path.home() / ".civ6-advisor"))
LOG_FILE = DIR / "steps.log"
REPORT_FILE = DIR / "诊断报告.txt"
MAX_BYTES = 512 * 1024
KEEP_LINES = 1500

_step: contextvars.ContextVar[str] = contextvars.ContextVar("civ6_step", default="")
_fh = None
_size = 0


def _open():
    global _fh, _size
    DIR.mkdir(parents=True, exist_ok=True)
    if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_BYTES:
        keep = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-KEEP_LINES:]
        LOG_FILE.write_text("\n".join(keep) + "\n", encoding="utf-8")
    # 行缓冲：每写一行就交给系统。程序或游戏崩溃都不会丢，也不用每行等硬盘
    _fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    _size = LOG_FILE.stat().st_size


def _write(line: str) -> None:
    global _fh, _size
    try:
        if _fh is None or _size > MAX_BYTES:
            if _fh is not None:
                _fh.close()
                _fh = None
            _open()
        text = time.strftime("%m-%d %H:%M:%S ") + line + "\n"
        _fh.write(text)
        _size += len(text) * 2
    except (OSError, ValueError):
        _fh = None


def note(msg: str) -> None:
    _write("· " + msg)


@contextmanager
def step(label: str):
    tok = _step.set(label)
    try:
        yield
    finally:
        _step.reset(tok)


def label_of(code: str) -> str:
    """这次读取叫什么：外面用 step() 起过名字就用它，否则取代码的第一行。"""
    cur = _step.get()
    if cur:
        return cur
    first = next((ln.strip() for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("--")), "")
    return "Lua: " + first[:50]


class Stat:
    """某一项读取这次运行以来的耗时。"""

    __slots__ = ("n", "ms", "worst", "fails", "lines")

    def __init__(self):
        self.n = self.ms = self.worst = self.fails = self.lines = 0


stats: dict[str, Stat] = {}


class _Rec:
    lines = 0
    ms: float | None = None  # 游戏实际用了多久；不填就算从头到尾（含排队、歇口气）


def group(label: str) -> str:
    """「可造列表(65536)」和「可造列表(131073)」算同一项。"""
    return re.sub(r"[（(].*", "", label).strip() or label


@contextmanager
def timed(label: str):
    """包住一次读取：前后写日志，累计耗时。"""
    rec = _Rec()
    st = stats.setdefault(group(label), Stat())
    _write(f"→ {label}")
    t0 = time.perf_counter()
    try:
        yield rec
    except BaseException as e:
        st.fails += 1
        _write(f"✗ {label} {type(e).__name__}: {str(e)[:120]}")
        raise
    ms = 1000 * (time.perf_counter() - t0) if rec.ms is None else rec.ms
    st.n += 1
    st.ms += ms
    st.worst = max(st.worst, ms)
    st.lines += rec.lines
    _write(f"✓ {label} {ms:.0f}ms {rec.lines}行")


def _tail(n: int) -> list[str]:
    try:
        return LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def last_unfinished() -> str | None:
    """上次运行最后一步如果只有「→」没有结束，返回那一步的名字（可能就是游戏崩溃的位置）。"""
    for ln in reversed(_tail(200)):
        body = ln[15:] if len(ln) > 15 else ln
        if body.startswith("· "):
            if "军师启动" in body or "军师退出" in body:
                return None
            continue
        if body.startswith("→ "):
            return body[2:]
        return None
    return None


def timing_table(top: int = 14) -> list[str]:
    """各项读取的耗时，按总时间从多到少。"""
    rows = sorted(((k, s) for k, s in stats.items() if s.n or s.fails), key=lambda x: -x[1].ms)[:top]
    return [f"  {k}：{s.n} 次" + (f"，平均 {s.ms / s.n:.0f} 毫秒，最慢 {s.worst:.0f} 毫秒" if s.n else "")
            + (f"，失败 {s.fails} 次" if s.fails else "") for k, s in rows]


def report(extra: dict[str, str] | None = None, tail: int = 160, samples: dict[str, list[str]] | None = None) -> Path:
    """生成诊断报告：环境、设置、耗时、最近的步骤日志，以及每一项读到的头几行原文。返回文件路径。"""
    lines = _tail(tail) or ["（还没有日志）"]
    head = [
        "文明6军师 诊断报告",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"系统：{platform.platform()}  Python {sys.version.split()[0]}",
    ]
    from civ6_advisor import __version__

    try:
        from importlib.metadata import version

        mcp = version("civ6-mcp")
    except Exception:  # noqa: BLE001  打包成 exe 时可能没带上
        mcp = "?"
    head.append(f"civ6-advisor {__version__}  civ6-mcp {mcp}")
    for k, v in (extra or {}).items():
        head.append(f"{k}：{v}")
    unfinished = last_unfinished()
    if unfinished:
        head.append(f"⚠ 最后一步没有完成：{unfinished}（如果游戏刚崩溃，多半就是这一步）")
    table = timing_table()
    if table:
        head += ["", "—— 每项读取用了多久（这次运行以来）——", *table]
    if samples:  # 真实对局的原始格式，开发者对照着查「读得对不对」
        head += ["", "—— 每一项最近读到的头几行 ——"]
        for k, rows in list(samples.items()):
            head += [f"[{k}]", *("  " + r for r in rows)]
    text = "\n".join(head + ["", f"—— 最近 {len(lines)} 行步骤日志 ——", *lines]) + "\n"
    DIR.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(text, encoding="utf-8")
    return REPORT_FILE
