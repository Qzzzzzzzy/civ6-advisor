"""胜利进度：五条路各走到哪了、下一步做什么、谁快赢了。"""

from __future__ import annotations

from dataclasses import dataclass

from civ6_advisor.game import Situation

DIPLO_NEED = 20


@dataclass
class Route:
    kind: str  # 科技 / 文化 / 征服 / 宗教 / 外交
    pct: float  # 0-100，按胜利条件算
    state: str  # 走到哪了
    next: str  # 下一步


VON = {"科技": "VICTORY_TECHNOLOGY", "文化": "VICTORY_CULTURE", "征服": "VICTORY_CONQUEST", "宗教": "VICTORY_RELIGIOUS",
       "外交": "VICTORY_DIPLOMATIC"}


def _need_visitors(x, who: int) -> int:
    """文化胜利要的来访游客：比其他每个文明的国内游客都多。"""
    return max((r.stay for r in x.victory if r.id != who), default=0) + 1


def routes(sit: Situation) -> list[Route]:
    """我方五条路线的进度，从高到低。没读到数据返回空。"""
    x = sit.extras
    if x is None or not x.victory:
        return []
    me = next((r for r in x.victory if r.id == x.me), None)
    if me is None:
        return []
    techs = sit.facts.techs if sit.facts else set()
    civics = sit.facts.civics if sit.facts else set()
    from civ6_advisor.production import _has_district

    port = any(_has_district(c, "DISTRICT_SPACEPORT") for c in sit.cities)
    out = []

    need = me.science_need
    pct = 100 * me.science / need if need else 0
    if "TECH_ROCKETRY" not in techs:
        nxt = "先把学院区、图书馆、大学补齐，一路研究到火箭学"
    elif not port:
        nxt = "在生产力最高的城造太空港"
    else:
        nxt = "太空港所在的城一直造太空项目，别的先放一放"
    out.append(Route("科技", pct, f"太空竞赛 {me.science}/{need}" if need else f"已研究 {len(techs)} 项科技", nxt))

    n = _need_visitors(x, me.id)
    if "CIVIC_HUMANISM" not in civics:
        nxt = "多造剧院广场，推人文主义解锁博物馆"
    elif "CIVIC_NATURAL_HISTORY" not in civics:
        nxt = "巨作位填满，推自然历史解锁自然学家和考古学家"
    else:
        nxt = "信仰买自然学家建国家公园，给每个文明都开商路和开放边境，后期买摇滚乐队"
    out.append(Route("文化", 100 * me.visitors / n, f"来访游客 {me.visitors}/{n}", nxt))

    if x.majors:
        out.append(Route("征服", 100 * max(0, x.capitals - 1) / max(1, x.majors - 1), f"占了 {max(0, x.capitals - 1)}/{x.majors - 1} 座别国首都",
                         "挑最近、军力最弱的邻居，带攻城单位拿首都"))
        if me.religion >= 0:
            out.append(Route("宗教", 100 * x.converted / x.majors, f"{x.converted}/{x.majors} 个文明多数城市信你的宗教",
                             "信仰全用来买传教士和使徒，先传信仰弱的邻居"))
    if not x.victory_on or VON["外交"] in x.victory_on:
        out.append(Route("外交", 100 * me.diplomatic / DIPLO_NEED, f"外交胜利点 {me.diplomatic}/{DIPLO_NEED}",
                         "攒外交支持，世界议会投给自己；多参加紧急状态和竞赛"))
    if x.victory_on:
        out = [r for r in out if VON[r.kind] in x.victory_on]
    for r in out:
        r.pct = max(0.0, min(100.0, r.pct))
    return sorted(out, key=lambda r: -r.pct)


def rivals_close(sit: Situation) -> list[tuple[str, str, float, str]]:
    """快赢的对手：[(文明, 哪种胜利, 百分比, 怎么拦)]，只说已经遇见的。"""
    x = sit.extras
    if x is None:
        return []
    out = []
    for r in x.victory:
        if r.id == x.me or not r.name:
            continue
        if r.science_need and r.science / r.science_need >= 0.5:
            out.append((r.name, "科技", 100 * r.science / r.science_need, "派间谍破坏太空港，或者联合别的文明打它有太空港的城"))
        n = _need_visitors(x, r.id)
        if n > 20 and r.visitors / n >= 0.65:
            mine = next((m.stay for m in x.victory if m.id == x.me), 0)
            out.append((r.name, "文化", 100 * r.visitors / n,
                        ("它要的游客数就卡在你的国内游客上：多造剧院广场、多推文化，国内游客会涨。" if mine + 1 >= n else "")
                        + "别给它开放边境、别和它通商路，实在拦不住就打它巨作多的城"))
        if r.religion >= 0 and x.majors:
            k = sum(1 for m in x.victory if m.majority == r.religion)
            if k / x.majors >= 0.6:
                out.append((r.name, "宗教", 100 * k / x.majors, "守住自己的城：买审判官清除外来宗教，用使徒打掉它的传教士；开战后可以直接踩掉传教单位"))
    return sorted(out, key=lambda r: -r[2])
