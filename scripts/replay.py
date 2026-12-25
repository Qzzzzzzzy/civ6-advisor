"""开发用：把一份运行记录还原成当时的局面，重新算一遍建议。

用法：python scripts/replay.py 记录.txt [--brief]

记录里存着每条查询最近一次的全部原文，这里把它们当成游戏的回答重新喂给军师。规则改了以后，
可以拿玩家的真实局面试一试；玩家说「建议不对」时，也不用再问他当时是什么情况。
跨回合的提醒（囤金币、建造者闲置）靠的是之前几回合，还原不出来。
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("CIV6_ADVISOR_HOME", tempfile.mkdtemp(prefix="civ6-replay-"))  # 别写进自己的日志

from civ_mcp.connection import LuaError  # noqa: E402

from civ6_advisor import report, runlog  # noqa: E402
from civ6_advisor.game import ReadOnlyGame, Situation, collect_situation  # noqa: E402
from civ6_advisor.link import GameLink, fingerprint  # noqa: E402
from civ6_advisor.rules import Finding, analyze  # noqa: E402
from civ6_advisor.skips import Skips  # noqa: E402

ESC = {"\\\\": "\\", "\\n": "\n", "\\r": "\r"}


class Recorded(GameLink):
    """记录里的原文就是游戏的回答。"""

    def __init__(self, rows: list[tuple[str, str, list[str]]]):
        super().__init__()
        self.rows, self.missing = rows, []

    async def _guarded(self, state, code, timeout, label):
        same = [r for r in self.rows if r[0] == label]
        hit = next((r for r in reversed(self.rows) if r[1] == fingerprint(code)), None)
        if label == "概况" and same:  # 有带探索度和不带的两种，用最近的那份，探索度另外补上
            lines = list(same[-1][2])
            if not any(ln.startswith("EXPLORE|") for ln in lines):
                lines += [ln for r in same for ln in r[2] if ln.startswith("EXPLORE|")][-1:]
            return lines
        if hit is None and same:  # 这条查询的代码改过，格式可能对不上
            self.missing.append(f"{label}（代码改过，用的是旧输出）")
            hit = same[-1]
        if hit is None:
            self.missing.append(label)
            raise LuaError("记录里没有这一项")
        return list(hit[2])


def load(text: str) -> tuple[dict[str, str], list[tuple[str, str, list[str]]]]:
    """记录 → 开头的各项设置，每条查询的原文。"""
    head, _, rest = text.partition("\n" + runlog.RAW_MARK + "\n")
    info = dict(ln.split("：", 1) for ln in head.split("\n\n")[0].splitlines() if "：" in ln)
    rows: list[tuple[str, str, list[str]]] = []
    for ln in rest.partition("\n——")[0].splitlines():
        if m := re.fullmatch(r"\[(.+) #(\w{8})\]", ln):
            rows.append((m[1], m[2], []))
        elif ln.startswith("  ") and rows:
            rows[-1][2].append(re.sub(r"\\[\\nr]", lambda m: ESC[m[0]], ln[2:]))
    return info, rows


async def replay(text: str) -> tuple[Situation, list[Finding], list[str]]:
    info, rows = load(text)
    skips = Skips()
    for label in info.get("跳过不读", "没有").split("、"):
        if label != "没有":
            skips.add(label)
    conn = Recorded(rows)
    sit = await collect_situation(ReadOnlyGame(conn=conn, skips=skips), lite=info.get("省心模式") == "开")
    style = info.get("流派", "没开")
    sit.playstyle = None if style == "没开" else style
    road = info.get("胜利路线", "")
    sit.route, sit.route_auto = road[:2] or None, "玩家选的" not in road
    return sit, analyze(sit), conn.missing


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    sit, findings, missing = asyncio.run(replay(text))
    print("\n".join(text.splitlines()[1:6]))
    if missing:
        print("\n记录里没有的：" + "、".join(dict.fromkeys(missing)))
    print("\n" + (report.full_brief(sit, findings) if "--brief" in sys.argv else report.findings_block(findings)))


if __name__ == "__main__":
    main()
