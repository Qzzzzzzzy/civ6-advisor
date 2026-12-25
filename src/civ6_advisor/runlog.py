"""每次运行留一份完整记录，出问题以后翻出来就能查。

一次运行一个文件：~/.civ6-advisor/runs/2026-12-25/111500.txt，每到新回合、和游戏断开、退出时重写一遍。里面有：
- 系统、版本、各项设置，每项读取用了多久
- 每回合给过哪些建议
- 最近一次读到的全部原文。scripts/replay.py 能用它把当时的局面原样还原出来
- 步骤日志（含程序自己的报错）、游戏的脚本日志末尾、Windows 记下的游戏崩溃

API Key、令牌和电脑用户名写进去之前就会去掉。logsync.py 负责把这些文件存到玩家自己的 GitHub。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from civ6_advisor import gameconfig, report, steplog

KEEP_RUNS = 30  # 本机最多留几次运行
KEEP_TURNS = 60  # 一份记录里留最近几回合的建议
ADVICE_PER_TURN = 8
MAX_STEPS = 3000
LUA_LINES = 150
SHORT_RUN = 120.0  # 没连上游戏、也没开多久的，不值得留

RAW_MARK = "—— 最近一次读到的原文 ——"
STEPS_MARK = "—— 步骤日志 ——"
RUNNING, QUIT, DIED = "还在运行", "正常退出", "没有正常结束"

LOCK = threading.Lock()  # 写记录的和上传的在两个线程


# ------------------------------------------------------------------ 去掉隐私


_SECRET = re.compile(r"github_pat_\w+|gh[pousr]_\w{20,}|\bsk-[\w-]{12,}")
_USER_DIR = re.compile(r"([A-Za-z]:(?:\\+|/)Users(?:\\+|/)|/home/|/Users/)[^\\/\r\n\"'|:*?<>]+", re.I)  # 用户名里可能有空格


def scrub(text: str, secrets: tuple[str, ...] = ()) -> str:
    """去掉 Key、令牌和电脑用户名。"""
    for s in (*secrets, os.environ.get("CIV6_LLM_API_KEY", "")):
        if len(s) >= 6:
            text = text.replace(s, "***")
    return _USER_DIR.sub(r"\1***", _SECRET.sub("***", text))


# ------------------------------------------------------------------ 从系统和游戏那里收集


def crash_events(seconds: float) -> list[str]:
    """最近这段时间里 Windows 记下的文明6崩溃：哪个模块、什么错误。"""
    if sys.platform != "win32":
        return []
    query = ("*[System[Provider[@Name='Application Error' or @Name='Application Hang'] and "
             f"TimeCreated[timediff(@SystemTime) <= {int(seconds * 1000)}]]]")
    try:
        xml = subprocess.run(["wevtutil", "qe", "Application", f"/q:{query}", "/c:20", "/rd:true", "/f:xml"], capture_output=True,
                             timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_events(xml)


def parse_events(xml: str) -> list[str]:
    out = []
    for ev in re.findall(r"<Event\b.*?</Event>", xml, re.S):
        d = re.findall(r"<Data[^>]*?(?:/>|>([^<]*)</Data>)", ev)
        if not d or "civilizationvi" not in d[0].lower():
            continue
        when = re.search(r"SystemTime=['\"]([^'\"]+)", ev)
        kind = "没有响应" if "Application Hang" in ev else "崩溃"
        text = f"{when[1][:19] if when else '?'}（UTC） {d[0]} {d[1] if len(d) > 1 else ''} {kind}"
        if kind == "崩溃" and len(d) > 7:
            text += f"，出错的模块 {d[3]} {d[4]}，错误代码 {d[6]}，位置 {d[7]}"
        out.append(text)
    return out


def crash_files(since: float) -> list[str]:
    """游戏或 Windows 留下的崩溃文件。只记名字和大小，不读内容。"""
    opts = gameconfig.find_appoptions()
    places = [(opts.parent, "*"), (opts.parent, "*/*")] if opts else []
    if local := os.environ.get("LOCALAPPDATA"):
        places.append((Path(local) / "CrashDumps", "Civilization*"))
    out = []
    for folder, pattern in places:
        for f in folder.glob(pattern):
            try:
                st = f.stat()
            except OSError:
                continue
            if st.st_mtime >= since and f.is_file() and re.search(r"dump|crash|\.m?dmp$", f.name, re.I):
                out.append(f"留下了崩溃文件 {f.parent.name}/{f.name}（{st.st_size // 1024} KB）")
    return out[:10]


def lua_log(since: float) -> list[str]:
    """游戏自己的脚本日志末尾：模组和界面脚本报错都在里面。这次运行期间没写过就不要。"""
    opts = gameconfig.find_appoptions()
    path = opts.parent / "Logs" / "Lua.log" if opts else None
    try:
        if path is None or path.stat().st_mtime < since:
            return []
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 64 * 1024))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [ln[:300] for ln in text.splitlines()[-LUA_LINES:]]


# ------------------------------------------------------------------ 一次运行


def one_line(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")


def section(title: str, lines) -> list[str]:
    lines = list(lines)
    return ["", title, *lines] if lines else []


def steps_of(run_id: str) -> list[str]:
    """步骤日志里属于这次运行的那一段。开头那行已经被裁掉，就是剩下的全部。"""
    lines = steplog.lines()
    first = next((i for i, ln in enumerate(lines) if ln.endswith(f"军师启动 {run_id}")), 0)
    return lines[first:][-MAX_STEPS:]


class RunLog:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or steplog.DIR / "runs"
        self.started = time.time()
        self.id = time.strftime("%Y-%m-%d/%H%M%S")
        self.path = self.folder / f"{self.id}.txt"
        self.who = ""  # 哪个文明
        self.last_turn: int | None = None
        self.turns: list[str] = []
        self.troubles: list[str] = []  # 断开、读取出错
        self.crashes: list[str] = []
        self.secrets: tuple[str, ...] = ()
        self.wanted = False  # 玩家自己点了「现在存一次」

    def begin(self) -> None:
        """补好上次没写完的，再在步骤日志里记下这次的开头。"""
        try:
            rescue(self.folder, steplog.last_crash)
        except OSError as e:
            steplog.note(f"没能补上次的记录：{e}")
        steplog.note(f"军师启动 {self.id}")

    def saw(self, sit, findings) -> None:
        """记下这回合给了哪些建议。"""
        o = sit.overview
        self.who = sit.civ.civ_name if sit.civ else o.civ_name
        self.last_turn = o.turn
        text = [f"第 {o.turn} 回合（{time.strftime('%H:%M:%S')}） 金 {o.gold:.0f}({o.gold_per_turn:+.0f}) 科 {o.science_yield:.0f} "
                f"文 {o.culture_yield:.0f} 信 {o.faith:.0f}；城 {len(sit.cities)}，单位 {len(sit.units)}，附近敌人 {len(sit.threats)}"]
        text += [f"  {f.priority.label[0]} {f.title}" + (f" → {f.action[:100]}" if f.action else "") for f in findings[:ADVICE_PER_TURN]]
        text += [f"  没读到 {e[:160]}" for e in sit.errors]
        self.turns.append("\n".join(ln.replace("\n", " ") for ln in text))
        del self.turns[:-KEEP_TURNS]

    def trouble(self, text: str) -> None:
        self.troubles.append(f"{time.strftime('%H:%M:%S')} {text}")
        del self.troubles[:-50]

    def after_loss(self, during: str = "") -> None:
        """在对局里和游戏断开以后：是玩家自己关了游戏，还是出了事。during 是断开时正在读的那一项。"""
        alive = gameconfig.game_running()
        self.crashes = crash_events(time.time() - self.started + 60) + crash_files(self.started)
        if during or alive or self.crashes:
            self.trouble("和游戏断开了" + (f"，当时正在读「{during}」" if during else "") + ("，游戏还在运行" if alive else "，游戏已经关了"))
        else:
            steplog.note("玩家关了游戏，系统没有记下崩溃")

    @property
    def worth_keeping(self) -> bool:
        return self.wanted or self.last_turn is not None or bool(self.troubles) or time.time() - self.started > SHORT_RUN

    def summary(self, state: str) -> str:
        """一句话概括，也用作上传时的说明。"""
        bits = [f"{self.who} 第 {self.last_turn} 回合" if self.last_turn is not None else "没进对局"]
        if self.crashes:
            bits.append("游戏崩溃过")
        elif self.troubles:
            bits.append(f"出过 {len(self.troubles)} 次问题")
        return "，".join([*bits, state])

    def compose(self, info: dict[str, str], game=None, sit=None, findings=(), state: str = RUNNING) -> str:
        raw = []
        for key, (label, lines) in (dict(game.conn.raw) if game is not None else {}).items():
            raw += [f"[{label} #{key}]", *("  " + one_line(ln) for ln in lines)]
        out = ["文明6军师 运行记录", "概要：" + self.summary(state), *steplog.environment(info)]
        out += section("—— 出过的问题 ——", self.troubles)
        out += section("—— 游戏崩溃的痕迹 ——", self.crashes)
        out += section("—— 每项读取用了多久（这次运行以来）——", steplog.timing_table(40))
        out += section(f"—— 每回合的建议（最近 {KEEP_TURNS} 回合，最新的在最后）——", self.turns)
        out += section("—— 现在的局势 ——", report.full_brief(sit, list(findings)).splitlines() if sit is not None else ())
        out += section(RAW_MARK, raw)
        out += section("—— 游戏的脚本日志末尾（Lua.log）——", lua_log(self.started - 600))
        out += section(STEPS_MARK, steps_of(self.id))
        return scrub("\n".join(out) + "\n", self.secrets)

    def save(self, info: dict[str, str], game=None, sit=None, findings=(), state: str = RUNNING) -> bool:
        if not self.worth_keeping:
            return False
        write(self.path, self.compose(info, game, sit, findings, state))
        prune(self.folder)
        return True


# ------------------------------------------------------------------ 文件


def write(path: Path, text: str) -> None:
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")  # 写到一半断电也不会毁掉上一份
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def read(path: Path) -> str:
    with LOCK:
        return path.read_text(encoding="utf-8", errors="replace")


def all_runs(folder: Path) -> list[Path]:
    """从旧到新。"""
    return sorted(folder.glob("*/*.txt"), key=lambda p: (p.parent.name, p.name))


def prune(folder: Path) -> None:
    for p in all_runs(folder)[:-KEEP_RUNS]:
        try:
            p.unlink()
            p.parent.rmdir()  # 空了才删得掉
        except OSError:
            pass


def rescue(folder: Path, crash: str = "") -> Path | None:
    """上次没有正常结束（死机、断电、军师自己崩溃）：把它最后那段步骤日志补进记录里。crash 是崩溃时各线程停在哪。"""
    lines = steplog.lines()
    starts = [i for i, ln in enumerate(lines) if "· 军师启动 " in ln]
    if not starts:
        return None
    run_id = lines[starts[-1]].rsplit(" ", 1)[-1]
    steps = lines[starts[-1]:]
    if not re.fullmatch(r"\d{4}-\d\d-\d\d/\d{6}", run_id) or any("· 军师退出" in ln for ln in steps):
        return None
    path = folder / f"{run_id}.txt"
    if path.exists():
        head = read(path).partition("\n" + STEPS_MARK)[0].replace(RUNNING, DIED, 1).rstrip("\n")
    elif len(steps) > 3:  # 一份记录都没来得及存，但已经开始读游戏了
        head = "\n".join(["文明6军师 运行记录", f"概要：第一回合还没读完，{DIED}", *steplog.environment()])
    else:
        return None
    body = [head, *section("—— 军师崩溃时停在这里 ——", crash.splitlines()), *section(STEPS_MARK, steps[-MAX_STEPS:])]
    write(path, scrub("\n".join(body) + "\n"))
    return path
