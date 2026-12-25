"""谁快赢了要拦。自己这边的胜利路线见 rules/route.py。"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.rules.base import Finding, Priority, rule
from civ6_advisor.victory import rivals_close


@rule
def rival_about_to_win(sit: Situation):
    for name, kind, pct, how in rivals_close(sit)[:2]:
        yield Finding(Priority.HIGH if pct >= 80 else Priority.MEDIUM, "外交", f"{name}的{kind}胜利已经走到 {pct:.0f}%",
                      "不拦的话它会比你先赢。", how + "。")
