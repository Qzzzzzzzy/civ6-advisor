"""胜利路线：自己离哪种胜利最近，谁快赢了要拦。"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.rules.base import Finding, Priority, rule
from civ6_advisor.victory import rivals_close, routes


@rule
def rival_about_to_win(sit: Situation):
    for name, kind, pct, how in rivals_close(sit)[:2]:
        yield Finding(Priority.HIGH if pct >= 80 else Priority.MEDIUM, "外交", f"{name}的{kind}胜利已经走到 {pct:.0f}%",
                      "不拦的话它会比你先赢。", how + "。")


@rule
def closest_victory(sit: Situation):
    mult = (sit.overview.speed_cost_multiplier or 100) / 100
    if sit.overview.turn / mult < 120:
        return
    rs = routes(sit)
    if not rs or rs[0].pct < 25:
        return
    top = rs[0]
    second = f"第二近的是{rs[1].kind}（{rs[1].pct:.0f}%）。" if len(rs) > 1 and rs[1].pct >= 10 else ""
    yield Finding(Priority.HIGH if top.pct >= 75 else Priority.MEDIUM, "流派", f"离{top.kind}胜利最近，{top.pct:.0f}%",
                  f"{top.state}。{second}后期别分心，资源集中到一条路上。", top.next + "。")
