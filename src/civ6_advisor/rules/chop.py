"""砍树和区域打折：两个新手基本不知道、但很赚的机制。来源见 knowledge/topics/chop_and_cost.md。"""

from __future__ import annotations

from collections import defaultdict

from civ6_advisor.game import Situation
from civ6_advisor.geo import Plot, hex_distance
from civ6_advisor.names import production_cn, resource_cn
from civ6_advisor.rules.base import Finding, Priority, rule

TECHS_TOTAL, CIVICS_TOTAL = 77, 61  # 风云变幻的科技/市政总数
WHAT_CN = {"FEATURE_FOREST": "树林", "FEATURE_JUNGLE": "雨林", "FEATURE_MARSH": "沼泽"}
# 这些文明的树林/雨林本身就值钱，不劝砍
KEEP = ("VIETNAM", "BRAZIL", "MAORI")


def chop_value(sit: Situation, base: int) -> int:
    """砍一次大约给多少生产力：基础 ×(1 + 9×进度)，进度取科技和市政里较高的一个。"""
    f = sit.facts
    if f is None:
        return base
    prog = min(1.0, max(len(f.techs) / TECHS_TOTAL, len(f.civics) / CIVICS_TOTAL))
    return int(base * (1 + 9 * prog) * (sit.overview.speed_cost_multiplier or 100) / 100)


def _worth(item: str) -> bool:
    from civ6_advisor.rules.decisions import EARLY_WONDERS
    from civ6_advisor.rules.wonders import STRONG

    return (item == "UNIT_SETTLER" or item.startswith("DISTRICT_")
            or item.startswith("BUILDING_") and any(k in item for k in (*EARLY_WONDERS, *STRONG)))


@rule
def chop_now(sit: Situation):
    f = sit.facts
    if f is None or not f.chops:
        return
    if sit.civ and any(k in sit.civ.civ_type.upper() for k in KEEP):
        return
    builders = [u for u in sit.units if u.build_charges > 0 and "BUILDER" in u.unit_type.upper()]
    if not builders:
        return
    by_city = defaultdict(list)
    for c in f.chops:
        if c.can_now and c.what.startswith("FEATURE_"):  # 石头、鹿留着改良，更长久
            by_city[c.city].append(c)
    best = None
    for city in sit.cities:
        item = (city.currently_building or "").upper()
        tiles = by_city.get(city.name)
        if not tiles or not _worth(item) or city.production <= 0 or city.production_turns_left < 3:
            continue
        tiles = sorted(tiles, key=lambda t: (-t.base, min(hex_distance(b.x, b.y, t.x, t.y) for b in builders)))[:2]
        total = sum(chop_value(sit, t.base) for t in tiles)
        saved = min(city.production_turns_left - 1, int(total / city.production))
        if saved >= 2 and (best is None or saved > best[0]):
            best = (saved, city, item, tiles, total)
    if best is None:
        return
    saved, city, item, tiles, total = best
    names = "、".join(f"{WHAT_CN.get(t.what) or resource_cn(t.what)}（{t.x},{t.y}）" for t in tiles)
    luxury = any(r.cls == "luxury" for r in f.improvable_now)
    keep = ""
    if any("HOLY_SITE" in d.upper() for d in city.districts or []):
        keep = "圣地旁边的树林会给信仰相邻加成，那几格别砍。"
    yield Finding(Priority.LOW if luxury else Priority.MEDIUM, "单位",
                  f"{city.name}砍 {len(tiles)} 格，{production_cn(item)}约快 {saved} 回合",
                  f"{names}，一共约 {total} 生产力，直接加到正在造的项目上。",
                  ("先把奢侈品改良完，再" if luxury else "") + "派建造者过去选「移除/收获」，每格用 1 次。"
                  "有对应的加速政策卡就先插卡再砍；总督马格努斯在城里能多拿 50%。" + keep,
                  city.city_id, [Plot(t.x, t.y, "improve", "砍") for t in tiles])


@rule
def district_discount(sit: Situation):
    """专业区打六折：总数够了以后，数量偏少的那种区域便宜 40%，放下的那一刻锁价。"""
    x = sit.extras
    if x is None or not x.districts:
        return
    c, u = x.districts_done, x.districts_unlocked
    cheap = [d for d in x.discounted() if d.type not in ("DISTRICT_GOVERNMENT", "DISTRICT_DIPLOMATIC_QUARTER")]
    if cheap:
        # 只说现在真有城市放得下的
        can: dict[str, list[str]] = {}
        for city in sit.cities:
            for o in sit.production_options.get(city.city_id, []):
                g = _generic(o.item_name)
                if any(d.type == g for d in cheap):
                    can.setdefault(g, []).append(city.name)
        if sit.production_options and not can:
            return
        show = [d for d in cheap if not can or d.type in can]
        names = "、".join(f"{production_cn(d.type)}（-{d.discount}%）" for d in show[:4])
        where = "；".join(f"{production_cn(k)}：{'、'.join(v[:3])}" for k, v in list(can.items())[:3])
        yield Finding(Priority.MEDIUM, "城市", f"区域打折中：{names}",
                      f"你建成了 {c} 个专业区、解锁了 {u} 种，数量偏少的那几种有折扣。每多解锁一种新区域，折扣就更难拿到。",
                      (f"现在能放的城：{where}。" if where else "")
                      + "先把区域放下去就锁定这个价格，不用马上造完，之后再切回来接着造。")
    elif 0 < u - c <= 1 and len(sit.cities) >= 2:
        yield Finding(Priority.LOW, "城市", "再建成 1 个专业区，就有区域能打折",
                      f"现在建成 {c} 个、解锁 {u} 种。建成总数追上解锁种类后，还没造过的那几种区域便宜约 40%。",
                      "手头有快造完的区域就先造完它，再去放新的。")


def _generic(item: str) -> str:
    from civ6_advisor.production import UNIQUE_DISTRICT_OF

    return UNIQUE_DISTRICT_OF.get(item, item)
