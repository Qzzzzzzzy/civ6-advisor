"""胜利进度：五条路各走到哪了、下一步做什么、谁快赢了、怎么拦。"""

from __future__ import annotations

from dataclasses import dataclass

from civ6_advisor.game import Situation

DIPLO_NEED = 20
SPACE_TECHS = ("TECH_ROCKETRY", "TECH_SATELLITES", "TECH_NANOTECHNOLOGY", "TECH_SMART_MATERIALS")  # 没读到太空项目时按这几项算


@dataclass
class Route:
    kind: str  # 科技 / 文化 / 征服 / 宗教 / 外交
    pct: float  # 0-100
    state: str  # 走到哪了
    next: str  # 下一步


VON = {"科技": "VICTORY_TECHNOLOGY", "文化": "VICTORY_CULTURE", "征服": "VICTORY_CONQUEST", "宗教": "VICTORY_RELIGIOUS",
       "外交": "VICTORY_DIPLOMATIC"}


def _need_visitors(x, who: int) -> int:
    """文化胜利要的来访游客：比其他每个文明的国内游客都多。"""
    return max((r.stay for r in x.victory if r.id != who), default=0) + 1


def _science(sit: Situation, me) -> Route:
    """科技胜利分三段：要用的科技研究了多少（占一半）、太空项目做完几个、飞船飞了多远。

    游戏给的「科技胜利点」在飞船出发以前一直是 0，光看它会以为自己什么都没做。
    """
    from civ6_advisor import tree
    from civ6_advisor.production import _has_district

    techs = sit.facts.techs if sit.facts else set()
    race = sit.race
    launches = race.launches if race else []
    want = [p.tech for p in launches if p.tech] or list(SPACE_TECHS)
    path = tree.of(sit).paths(want, techs) if techs or sit.facts and sit.overview.turn <= 20 else None
    done = sum(1 for p in launches if p.done)
    flies = any("EXOPLANET" in p.type for p in launches) or not launches
    study = path.have / path.total if path and path.total else 0.0
    built = done / len(launches) if launches else 0.0
    flown = me.science / me.science_need if flies and me.science_need else 0.0
    pct = 100 * (0.5 * study + 0.35 * built + 0.15 * flown if flies else 0.5 * study + 0.5 * built)

    port = any(_has_district(c, "DISTRICT_SPACEPORT") for c in sit.cities)
    if launches and done == len(launches) and flies:
        state = f"飞船在路上，{me.science}/{me.science_need} 光年"
        nxt = "多造激光站，每座让飞船每回合多飞 1 光年"
    elif done:
        state, nxt = f"太空项目 {done}/{len(launches)}", "宇航中心所在的城一直造太空项目，别的先放一放"
    else:
        state = f"要用的科技 {path.have}/{path.total}" if path else f"已研究 {len(techs)} 项科技"
        nxt = ("先把学院区、图书馆、大学补齐，一路研究到火箭学" if "TECH_ROCKETRY" not in techs
               else "宇航中心所在的城一直造太空项目，别的先放一放" if port else "在生产力最高的城造宇航中心")
    return Route("科技", pct, state, nxt)


def routes(sit: Situation) -> list[Route]:
    """我方五条路线的进度，从高到低。没读到数据返回空。"""
    x = sit.extras
    if x is None or not x.victory:
        return []
    me = next((r for r in x.victory if r.id == x.me), None)
    if me is None:
        return []
    civics = sit.facts.civics if sit.facts else set()
    out = [_science(sit, me)]

    n = _need_visitors(x, me.id)
    if "CIVIC_HUMANISM" not in civics:
        nxt = "多造剧院广场，推人文主义解锁博物馆"
    elif "CIVIC_CONSERVATION" not in civics:
        nxt = "把巨作位填满，和每个文明通商路、开放边境；推自然历史造考古学家，再推自然保护建国家公园"
    else:
        nxt = "信仰买自然学家建国家公园，后期买摇滚乐队，专门派去国内游客最多的那个文明"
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


def _stop_diplomacy(sit: Situation) -> str:
    n = sit.race.congress(sit.overview.turn) if sit.race else None
    when = f"（还有 {n} 回合开）" if n else ""
    return f"下次世界议会{when}有「外交胜利」这条决议时，选扣分那一项、目标选它，把外交支持都压上。别把外交支持卖给它"


def rivals_close(sit: Situation) -> list[tuple[str, str, float, str]]:
    """快赢的对手：[(文明, 哪种胜利, 百分比, 怎么拦)]，只说已经遇见的。"""
    x = sit.extras
    if x is None:
        return []
    out = []
    total = len(sit.race.launches) if sit.race else 0
    flies = bool(sit.race) and any("EXOPLANET" in p.type for p in sit.race.launches)
    for r in x.victory:
        if r.id == x.me or not r.name:
            continue
        n = sit.race.launched.get(r.id, 0) if sit.race else 0
        flown = r.science / r.science_need if r.science_need else 0.0
        if flies and r.science:  # 飞船已经在飞，几个项目肯定都做完了
            n = total
        space = 0.85 * n / total + 0.15 * flown if total else flown
        if total and n >= 2 or space >= 0.5:
            how = ("飞船已经出发了，只能抢在它前面赢，或者打下它造激光站的城" if total and n == total else
                   "派间谍破坏它的宇航中心，或者联合别的文明打它有宇航中心的城")
            out.append((r.name, "科技", 100 * space, how))
        need = _need_visitors(x, r.id)
        if need > 20 and r.visitors / need >= 0.65:
            mine = next((m.stay for m in x.victory if m.id == x.me), 0)
            out.append((r.name, "文化", 100 * r.visitors / need,
                        ("它要的游客数就卡在你的国内游客上：多造剧院广场、多推文化，国内游客会涨。" if mine + 1 >= need else "")
                        + "别给它开放边境、别和它通商路，实在拦不住就打它巨作多的城"))
        if r.religion >= 0 and x.majors:
            k = sum(1 for m in x.victory if m.majority == r.religion)
            if k / x.majors >= 0.6:
                out.append((r.name, "宗教", 100 * k / x.majors, "守住自己的城：买审判官清除外来宗教，用使徒打掉它的传教士；开战后可以直接踩掉传教单位"))
        if r.diplomatic >= 13:
            out.append((r.name, "外交", 100 * r.diplomatic / DIPLO_NEED, _stop_diplomacy(sit)))
    return sorted(out, key=lambda r: -r[2])
