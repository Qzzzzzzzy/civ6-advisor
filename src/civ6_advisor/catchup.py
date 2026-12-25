"""哪样慢了、慢在哪、先补什么。

「路线」页的「跟不跟得上」和每 25 回合的小结用：只说现在就能动手的，按能补回多少排。
"""

from __future__ import annotations

from civ6_advisor import pace
from civ6_advisor.buildings import generic
from civ6_advisor.game import Situation
from civ6_advisor.names import DISTRICTS, building_cn, governor_cn, policy_cn, type_name

# 哪一样 → (靠哪种区域, 区域要的科技市政, [(建筑, 要的科技市政, 能替代的)])
CHAIN = {
    "sci": ("CAMPUS", "TECH_WRITING", (("LIBRARY", "TECH_WRITING", ()), ("UNIVERSITY", "TECH_EDUCATION", ()), ("RESEARCH_LAB", "TECH_CHEMISTRY", ()))),
    "cul": ("THEATER", "CIVIC_DRAMA_POETRY", (("AMPHITHEATER", "CIVIC_DRAMA_POETRY", ()), ("MUSEUM_ART", "CIVIC_HUMANISM", ("MUSEUM_ARTIFACT",)),
                                              ("BROADCAST_CENTER", "TECH_RADIO", ("FILM_STUDIO",)))),
}
# 哪一样 → [(政策卡, 哪项市政解锁, 推出哪项就过时, 有什么用)]
CARDS = {
    "sci": (("NATURAL_PHILOSOPHY", "CIVIC_RECORDED_HISTORY", "CIVIC_CLASS_STRUGGLE", "学院区的相邻加成翻倍"),
            ("RATIONALISM", "CIVIC_THE_ENLIGHTENMENT", "", "学院区里的建筑多给科技")),
    "cul": (("AESTHETICS", "CIVIC_MEDIEVAL_FAIRES", "CIVIC_PROFESSIONAL_SPORTS", "剧院广场的相邻加成翻倍"),),
}


def _names(cities: list, n: int = 3) -> str:
    more = f" 等 {len(cities)} 座" if len(cities) > n else ""
    return "、".join(c.name for c in cities[:n]) + more


def _busy(city, *items: str) -> bool:
    return (city.currently_building or "").upper() in items


def _chain(sit: Situation, key: str, known: set[str]) -> list[tuple[float, str]]:
    """缺区域、缺建筑。"""
    from civ6_advisor.production import _has_district

    d, tech, chain = CHAIN[key]
    if tech not in known:
        return [(20.0, f"先研究「{type_name(tech, sit)}」，才能放{DISTRICTS[d]}")] if known and pace.std_turn(sit) >= 35 else []
    out = []
    want = max(2, round(len(sit.cities) * (0.8 if key == "sci" else 0.6)))
    have = [c for c in sit.cities if _has_district(c, "DISTRICT_" + d)]
    none = sorted((c for c in sit.cities if c not in have and not _busy(c, "DISTRICT_" + d)), key=lambda c: -c.population)
    if none and len(have) < want:
        out.append((12.0 * min(len(none), want - len(have)), f"{_names(none[:max(1, want - len(have))])}还没有{DISTRICTS[d]}，先放上"))
    for i, (b, need, same) in enumerate(chain):
        if need not in known:
            out.append((2.0, f"往「{type_name(need, sit)}」推，出来就能造{building_cn(b)}"))
            break
        lack = [c for c in have if not {generic(x) for x in c.buildings or []} & {b, *same} and not _busy(c, "BUILDING_" + b)]
        if lack:
            out.append(((4.0 + i) * len(lack), f"{_names(lack)}的{DISTRICTS[d]}缺{building_cn(b)}，造得慢就花金币买"))
    return out


def reasons(sit: Situation, key: str, k: int = 3) -> list[str]:
    """这一样为什么慢、先做什么，最多 k 条。key：sci 科技 / cul 文化 / cities 城市。"""
    f, o = sit.facts, sit.overview
    known = f.techs | f.civics if f else set()
    cards = {s.current_policy for s in sit.government.slots if s.current_policy} if sit.government else None
    turn, short = pace.std_turn(sit), round(pace.line("cities", pace.std_turn(sit))) - len(sit.cities)
    out: list[tuple[float, str]] = []
    if key == "cities":
        if cards is not None and "CIVIC_EARLY_EMPIRE" in known and "POLICY_COLONIZATION" not in cards:
            out.append((5, f"插「{policy_cn('COLONIZATION')}」，造开拓者快一半"))
        if sit.settle_spots:
            out.append((8, f"附近还看得见 {len(sit.settle_spots)} 个能落城的好地方，先派开拓者去占"))
        if o.gold >= 250:
            out.append((6, f"手上有 {o.gold:.0f} 金，直接买一个开拓者"))
        return [t for _, t in sorted(out, key=lambda x: -x[0])][:k] if turn <= 135 else ["这时候再铺新城回本慢，把现有的城补齐更划算"]
    out += _chain(sit, key, known)
    for p, civic, gone, why in CARDS[key]:
        if cards is not None and civic in known and gone not in known and f"POLICY_{p}" not in cards and len(sit.cities) >= 2:
            out.append((9, f"插「{policy_cn(p)}」：{why}"))
    g = sit.governors
    if g is not None and not any(a.governor_type == "GOVERNOR_THE_EDUCATOR" and a.assigned_city_id != -1 for a in g.appointed) and (
            g.points_available or g.appointed):
        big = max(sit.cities, key=lambda c: c.population, default=None)
        if big is not None and big.population >= 5 and g.points_available:
            out.append((7, f"把{governor_cn('GOVERNOR_THE_EDUCATOR')}派到{big.name}，科技和文化都涨"))
    if short >= 1 and turn <= 135:
        out.append((3.5 * short, f"城少 {short} 座，多一座城就能多放一套区域"))
    if key == "cul":
        bare = [c for c in sit.cities if not any(generic(b) == "MONUMENT" for b in c.buildings or []) and not _busy(c, "BUILDING_MONUMENT")]
        if bare and turn <= 120:
            out.append((3.0 * len(bare), f"{_names(bare)}还没有{building_cn('MONUMENT')}"))
    crowd = sum(c.population for c in sit.cities) / len(sit.cities) if sit.cities else 0
    if turn >= 60 and crowd < min(9.0, turn / 18):
        out.append((4, f"每座城平均才 {crowd:.0f} 个人口，先加住房和粮食，人多了产出才上得来"))
    return [t for _, t in sorted(out, key=lambda x: -x[0])][:k]
