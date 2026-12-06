"""奇观：正在造社区评价偏低的奇观时提醒一下（knowledge/topics/wonders.md）。"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.names import production_cn
from civ6_advisor.rules.base import Finding, Priority, game_phase, rule

# 关键字 → 为什么新手一般不急着造（按 Game Rant 排行 + 社区讨论，只是参考）
WEAK = {
    "STONEHENGE": "约 180 生产力，差不多一个开拓者加一个建造者；除非走宗教要抢大预言家",
    "GREAT_BATH": "只在河流泛滥平原多的地方有用",
    "GREAT_LIGHTHOUSE": "海军加成小",
    "HANGING_GARDENS": "前期直接多铺城比 +15% 增长划算",
    "COLOSSUS": "收益小，前期内陆资源更值钱",
    "STATUE_OF_ZEUS": "送的单位到手时可能已经过时",
    "MACHU_PICCHU": "收益小、造价高",
    "APADANA": "收益偏小",
    "HUEY_TEOCALLI": "只有湖多的时候才值",
    "STATUE_LIBERTY": "后期作用小",
    "BROADWAY": "来得太晚",
    "TORRE_DE_BELEM": "收益偏小",
}
STRONG = ("ORACLE", "PYRAMIDS", "COLOSSEUM", "HALICARNASSUS", "KILWA", "FORBIDDEN_CITY", "RUHR", "ETEMENANKI")


def _key(item: str) -> str:
    return item.upper().removeprefix("BUILDING_")


@rule
def weak_wonder(sit: Situation):
    phase = game_phase(sit)
    for c in sit.cities:
        item = (c.currently_building or "").upper()
        if not item.startswith("BUILDING_"):
            continue
        k = _key(item)
        why = next((v for kw, v in WEAK.items() if kw in k), None)
        if not why:
            continue
        early = phase in ("开局", "前期")
        pr = Priority.MEDIUM if early and len(sit.cities) < 4 else Priority.LOW
        yield Finding(pr, "城市", f"{c.name}在造{production_cn(item)}：社区评价偏低",
                      f"{why}。奇观被别人抢先的话，投入的生产力基本拿不回来。",
                      ("前期城少时，开拓者、建造者、纪念碑通常更划算；" if early else "")
                      + "如果是为了流派或特定加成，可以忽略这条。", city_id=c.city_id, tag="")
