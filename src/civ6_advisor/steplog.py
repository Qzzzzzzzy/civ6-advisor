"""步骤日志：记录军师对游戏的每一次读取（开始/结束/耗时），每行立即写出。

游戏如果在某次读取时崩溃，日志最后一行会停在「→ 某某」而没有「✓」，
下次启动时就能告诉玩家（和开发者）是哪一步出的事。日志文件：~/.civ6-advisor/steps.log

轮询（每几秒问一次第几回合）不记进来，否则几分钟就把日志刷满，真正有用的几行反而看不到。

程序自己的警告和错误也收进来（capture）：打包成 exe 以后没有控制台，不收就没人看得到。
"""

from __future__ import annotations

import contextvars
import faulthandler
import hashlib
import logging
import os
import platform
import re
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

DIR = Path(os.environ.get("CIV6_ADVISOR_HOME", Path.home() / ".civ6-advisor"))
LOG_FILE = DIR / "steps.log"
REPORT_FILE = DIR / "诊断报告.txt"
CRASH_FILE = DIR / "crash.log"  # 军师自己崩溃时，Python 把各线程停在哪写在这里
MAX_BYTES = 1024 * 1024
KEEP_LINES = 6000

_step: contextvars.ContextVar[str] = contextvars.ContextVar("civ6_step", default="")
_fh = None
_size = 0
_lock = threading.Lock()  # 读游戏的线程、界面、上传日志的线程都会写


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
    with _lock:
        try:
            if _fh is None or _size > MAX_BYTES:
                if _fh is not None:
                    _fh.close()
                    _fh = None
                _open()
            text = time.strftime("%m-%d %H:%M:%S ") + " ".join(line.splitlines()) + "\n"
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


# ------------------------------------------------------------------ 程序自己的错误


def where(tb, n: int = 4) -> str:
    """错在哪：从最里面往外几层，「military.py:52 threats」这样。"""
    return " ← ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(traceback.extract_tb(tb)[-n:]))


class _Warnings(logging.Handler):
    def emit(self, r: logging.LogRecord) -> None:
        text = r.getMessage()
        if r.exc_info and r.exc_info[2]:
            text += "｜" + where(r.exc_info[2])
        note(f"[{r.name.removeprefix('civ6_advisor.')}] {text}"[:600])


last_crash = ""  # 上次运行时军师自己崩溃留下的
_crash_fh = None


def capture() -> None:
    """把程序的警告、没人处理的错误、崩溃都写进日志。启动时调用一次。"""
    global _crash_fh, last_crash
    if _crash_fh is not None:
        return
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        if CRASH_FILE.exists():
            last_crash = CRASH_FILE.read_text(encoding="utf-8", errors="replace")[-6000:].strip()
        _crash_fh = open(CRASH_FILE, "w", encoding="utf-8")
        faulthandler.enable(_crash_fh)
    except (OSError, ValueError):
        pass
    for name in ("civ6_advisor", "civ_mcp"):
        logging.getLogger(name).addHandler(_Warnings(logging.WARNING))
    old = sys.excepthook

    def hook(tp, e, tb):
        note(f"程序出错 {tp.__name__}: {str(e)[:300]}｜{where(tb, 8)}")
        if sys.stderr is not None:
            old(tp, e, tb)

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


# ------------------------------------------------------------------ 看日志


def lines() -> list[str]:
    try:
        return LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _tail(n: int) -> list[str]:
    return lines()[-n:]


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
    rows = sorted(((k, s) for k, s in list(stats.items()) if s.n or s.fails), key=lambda x: -x[1].ms)[:top]
    return [f"  {k}：{s.n} 次" + (f"，平均 {s.ms / s.n:.0f} 毫秒，最慢 {s.worst:.0f} 毫秒" if s.n else "")
            + (f"，失败 {s.fails} 次" if s.fails else "") for k, s in rows]


@lru_cache
def code_id() -> str:
    """源码的指纹。直接跑源码的人版本号都一样，靠它对得上是哪一次提交。"""
    if getattr(sys, "frozen", False):
        return "exe"
    root, h = Path(__file__).parent, hashlib.md5()
    for p in sorted(root.rglob("*.py"), key=lambda p: p.relative_to(root).as_posix()):
        h.update(p.relative_to(root).as_posix().encode() + p.read_bytes().replace(b"\r", b""))
    return "源码 " + h.hexdigest()[:8]


def environment(extra: dict[str, str] | None = None) -> list[str]:
    """系统、版本，以及调用方给的各项设置。"""
    from civ6_advisor import __version__

    try:
        from importlib.metadata import version

        mcp = version("civ6-mcp")
    except Exception:  # noqa: BLE001  打包成 exe 时可能没带上
        mcp = "?"
    return [f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"系统：{platform.platform()}  Python {sys.version.split()[0]}",
            f"civ6-advisor {__version__}（{code_id()}）  civ6-mcp {mcp}",
            *(f"{k}：{v}" for k, v in (extra or {}).items())]


def report(extra: dict[str, str] | None = None, tail: int = 160, samples: dict[str, list[str]] | None = None) -> str:
    """简短的诊断报告：环境、设置、耗时、最近的步骤日志，以及每一项读到的头几行原文。适合直接粘贴。"""
    lines = _tail(tail) or ["（还没有日志）"]
    head = ["文明6军师 诊断报告", *environment(extra)]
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
    return "\n".join(head + ["", f"—— 最近 {len(lines)} 行步骤日志 ——", *lines]) + "\n"
