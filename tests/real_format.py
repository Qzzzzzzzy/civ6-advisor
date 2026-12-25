"""假的游戏连接：按 civ6-mcp 真实查询的输出格式返回原始文本行。

演示数据（mock.py）是整理过的，和真实游戏的原始格式不完全一样；只用它测试会漏掉口径问题。
"""

import re

from civ_mcp import lua as lq

from civ6_advisor.game import ReadOnlyGame
from civ6_advisor.guard import BUSY, CORE, GUARD_LUA
from civ6_advisor.link import GameLink
from civ6_advisor.skips import Skips
from civ6_advisor.tree import FALLBACK

GUARD_HEAD = GUARD_LUA.removesuffix("end\n")  # 后面可能还跟着忙碌标志的检查

CITY = "{id}|{name}|{xy}|{pop}|10.0|{prod}|6.0|5.0|3.0|1.0|{housing}|{am}|{grow}|{item}|{left}|28|200/200|0/0|{targets}||{dist}|100.0|100.0|{loy}|{flip}|3.0|5.0|20||{gar}"


def city(id=65536, name="长沙", xy="20,14", pop=8, prod=12.0, housing=12.0, am=5, grow=6, item="nothing", left=0,
         targets="", dist="", loy=2.0, flip=0, gar=""):
    return CITY.format(**locals())


def tree_lines(boosted=lambda t: False) -> list[str]:
    """科技树查询的原始输出：用后备表的前置和花费。"""
    return [f"NODE|{n.type}|{n.cost}|{n.cost * 4 // 10 if boosted(n.type) else 0}|{int(boosted(n.type))}|{n.era}|{','.join(n.needs)}"
            for n in FALLBACK.nodes.values()]


def race_lines(done=0, congress=12, visitors=("1|3|0|1",), capitals=("1|34|14|哈拉和林",), limit=501) -> list[str]:
    """胜利条件查询的原始输出：风云变幻的四个太空项目加两种激光站。"""
    ps = [("LAUNCH_EARTH_SATELLITE", 900, "ROCKETRY"), ("LAUNCH_MOON_LANDING", 1500, "SATELLITES"), ("LAUNCH_MARS_BASE", 1800, "NANOTECHNOLOGY"),
          ("LAUNCH_EXOPLANET_EXPEDITION", 2100, "SMART_MATERIALS"), ("ORBITAL_LASER", 600, "OFFWORLD_MISSION"), ("TERRESTRIAL_LASER", 600, "OFFWORLD_MISSION")]
    return [*(f"PROJECT|PROJECT_{p}|{c}|{int(i < done)}|0|TECH_{t}" for i, (p, c, t) in enumerate(ps)), "LAUNCHED|1|0", f"LIMIT|{limit}",
            f"CONGRESS|{congress}", "TOURISM|3", *(f"VISITORS|{v}" for v in visitors), *(f"CAPITAL|{c}" for c in capitals)]


def lines() -> dict:
    """一局 T60 左右、标准速度、风云变幻规则的原始输出。"""
    return {
        "tree": tree_lines(), "race": race_lines(),
        "overview": [
            "60|0|中国|秦始皇|300.0|8.0|20.0|12.0|30.0|书写|法典|2|5|120|0|0|11|20.0|12.0",
            "RANK|1|蒙古|100", "EXPLORE|300|1200", "RELSLOTS|1|4", "ERA|古典时代|10|12|24", "MAXTURNS|500",
            "DIFFICULTY|国王", "UNITBREAKDOWN|弓箭手:1|3", "SPEED|GAMESPEED_STANDARD|标准|100"],
        "cities": [
            # am 是「需要 + 现有」：长沙需要 4、现有 1 → 5，实际差 3；荆州需要 1、现有 3 → 4，盈余 2
            city(dist="DISTRICT_CAMPUS@21,14;DISTRICT_HOLY_SITE@20,15",
                 targets="UNIT_WARRIOR@22,14(100hp);UNIT_TRADER@20,13(100hp)"),
            city(id=131073, name="荆州", xy="26,14", pop=3, am=4, item="UNIT_BUILDER", left=3),
            "CITYBLDG|65536|PALACE,MONUMENT",
            "CITYTILES|65536|IVORY@20,14,SILK@21,14,WHEAT@19,13|",
            "DIST|长沙|荆州|6"],
        "units": [
            "131072|0|弓箭手|UNIT_ARCHER|21,13|2/2|40/100|15|25|0||0|0||0||",
            "196609|1|老子|UNIT_GREAT_PROPHET|20,14|2/2|100/100|0|0|1||0|0||0||",
            "262146|2|传教士|UNIT_MISSIONARY|20,16|3/3|100/100|0|0|3||0|0||0||道教"],
        "threats": [
            "THREAT|63|Barbarian|UNIT_BARBARIAN_HORSEMAN|22,14|100/100|CS:36|RS:0|dist:2|cs:1|uid:9",
            "THREAT|12|卡布尔|UNIT_SWORDSMAN|27,15|100/100|CS:35|RS:0|dist:1|cs:1|uid:10"],
        "tech": [
            "CURRENT|书写|3|法典|2", "COMPLETED|8|5",
            "TECH|书写|TECH_WRITING|50|40|3|UNBOOSTED|遇见另一个文明|图书馆|TECH_POTTERY|ERA_ANCIENT",
            "TECH|灌溉|TECH_IRRIGATION|50|0|5|BOOSTED||种植园|TECH_POTTERY|ERA_ANCIENT",
            "CIVIC|法典|CIVIC_CODE_OF_LAWS|20|0|2|UNBOOSTED|||ERA_ANCIENT",
            "CIVIC|戏剧与诗歌|CIVIC_DRAMA_POETRY|120|50|10|BOOSTED|||ERA_CLASSICAL"],
        "diplomacy": ["CIV|1|蒙古|成吉思汗|1|0|DENOUNCED|25|1|0|0|0|0", "MILITARY|1|300|100", "CIVCITIES|1|4"],
        "notifications": [
            "NOTIF|NOTIFICATION_CONSIDER_GOVERNMENT_CHANGE|可以更换政体|60|-1,-1",
            "NOTIF|NOTIFICATION_UNIT_PROMOTION_AVAILABLE|单位可以晋升|60|21,13",
            "NOTIF|NOTIFICATION_GOVERNOR_ESTABLISHED|总督已就职|60|20,14",
            "TOTAL|3|3"],
        "rivals": ["RIVAL|1|蒙古|130|4|18|18.0|9.0|10.0|300|9|6|20.0|0|0|IRON:4"],
        "policies": [
            "GOV|NONE|None|2",
            "SLOT|0|SLOT_ECONOMIC|NONE|Empty", "SLOT|1|SLOT_WILDCARD|NONE|Empty",
            "AVAIL|POLICY_ISOLATIONISM|孤立主义|不能训练开拓者|SLOT_WILDCARD",
            "AVAIL|POLICY_URBAN_PLANNING|城市规划|全部城市 +1 生产力|SLOT_ECONOMIC",
            "AVAIL|POLICY_REVELATION|启示|每回合 +2 大预言家点数|SLOT_GREAT_PERSON"],
        "governors": [
            "STATUS|2|1|0",
            "APPOINTED|GOVERNOR_THE_EDUCATOR|平加拉|教育家|65536|长沙|1|0",
            "GOV_PROMO|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_SPACE_INITIATIVE|太空计划|太空项目 +30%|3|2",
            "GOV_PROMO|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_GRANTS|拨款|伟人点翻倍|2|1",
            "GOV_PROMO|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER|研究员|每人口 +1 科技|1|0",
            "GOV_PROMO|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_CONNOISSEUR|鉴赏家|每人口 +1 文化|1|2"],
        "city_states": ["TOKENS|1", "CS|12|卡布尔|Militaristic|0|-1|None|0", "CS|13|日内瓦|Scientific|2|63|None|1"],
        "identity": ["ID|CIVILIZATION_CHINA|LEADER_QIN|中国|秦始皇"],
        "facts": ["TECH|TECH_POTTERY", "TECH|TECH_MINING", "CIVIC|CIVIC_FOREIGN_TRADE",
                  "RES|长沙|19|13|RESOURCE_WHEAT|RESOURCECLASS_BONUS|IMPROVEMENT_FARM||1", "TERR|RIVER|6", "MIL|100"],
        "pantheon": ["STATUS|0|None|None|30.0", "BELIEF|BELIEF_DIVINE_SPARK|神圣火花|伟人点 +1"],
        "precise": ["AMEN|65536|1|4", "AMEN|131073|3|1", "UPROMO|131072", "PANCOST|25",
                    "GOVSEEN|GOVERNOR_THE_EDUCATOR",
                    "GOVOK|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER",
                    "GOVOK|GOVERNOR_THE_EDUCATOR|GOVERNOR_PROMOTION_EDUCATOR_CONNOISSEUR"],
        "extras": ["TRADE|1|0|0", "ERA|NORMAL|20|1|1",
                   "VON|VICTORY_TECHNOLOGY,VICTORY_CULTURE,VICTORY_CONQUEST,VICTORY_RELIGIOUS,VICTORY_DIPLOMATIC",
                   "VIC|0|中国|0|50|1|2|12|-1|-1", "VIC|1|蒙古|0|50|0|1|10|-1|-1", "VIC|2||0|50|0|0|15|3|3",
                   "VME|0|1|3|0"],
        "production": [
            "UNITS:", "UNIT|UNIT_BUILDER|60|5|240", "UNIT|UNIT_ARCHER|60|5|240", "UNIT|UNIT_SETTLER|110|9|440",
            "BUILDINGS:", "BUILDING|BUILDING_LIBRARY|90|8|360", "BUILDING|BUILDING_WALLS|80|7|320",
            "DISTRICTS:", "DISTRICT|DISTRICT_THEATER|60|5|-1", "PROJECTS:", "REPAIRS:"],
        "hints": ["HTECH|TECH_WRITING|50", "HBUILD|65536|BUILDING_LIBRARY"],
        "sync": ["SYNC|cities|65536:0,131073:7", "SYNC|tech|3:1"],
        "settle": ["NONE"],
        "district": ["DPLOT|21,15|0|0|0|0|2|2|平原（丘陵） Hills 森林"],
    }


CHAIN = {  # 区域 → 依次能造的建筑和造价
    "CAMPUS": [("LIBRARY", 90), ("UNIVERSITY", 250), ("RESEARCH_LAB", 440)],
    "THEATER": [("AMPHITHEATER", 150), ("MUSEUM_ART", 290), ("BROADCAST_CENTER", 440)],
    "COMMERCIAL_HUB": [("MARKET", 120), ("BANK", 280), ("STOCK_EXCHANGE", 330)],
    "INDUSTRIAL_ZONE": [("WORKSHOP", 175), ("FACTORY", 330), ("COAL_POWER_PLANT", 300)],
    "HARBOR": [("LIGHTHOUSE", 120), ("SHIPYARD", 290), ("SEAPORT", 440)],
    "HOLY_SITE": [("SHRINE", 70), ("TEMPLE", 120)], "ENCAMPMENT": [("BARRACKS", 90), ("ARMORY", 195)],
    "ENTERTAINMENT_COMPLEX": [("ARENA", 150), ("ZOO", 360)],
}


def can_build(prod: float, districts=(), buildings=(), extra=(), units=(), more_districts=True) -> list[str]:
    """按前置关系生成一座城的可造列表：每个区域只给下一级建筑。"""
    def ln(kind, item, cost, gold=True):
        return f"{kind}|{item}|{cost}|{max(1, round(cost / max(prod, 1)))}|{cost * 4 if gold else -1}"

    out = ["UNITS:"] + [ln("UNIT", "UNIT_" + u, c) for u, c in units] + ["BUILDINGS:"]
    for b, c in (("MONUMENT", 60), ("GRANARY", 65), ("WALLS", 80), ("SEWER", 200)):
        if b not in buildings:
            out.append(ln("BUILDING", "BUILDING_" + b, c))
    for d in districts:
        nxt = next(((b, c) for b, c in CHAIN.get(d, []) if b not in buildings), None)
        if nxt:
            out.append(ln("BUILDING", "BUILDING_" + nxt[0], nxt[1]))
    out += [ln("BUILDING", "BUILDING_" + b, c, False) for b, c in extra]
    out.append("DISTRICTS:")
    if more_districts:
        out += [ln("DISTRICT", "DISTRICT_" + d, 200, False) for d in CHAIN if d not in districts]
    out.append("PROJECTS:")
    out += [ln("PROJECT", "PROJECT_ENHANCE_DISTRICT_" + d, 100, False) for d in districts if d in CHAIN]
    return out + ["REPAIRS:"]


# 查询文本里的特征 → 对应哪组数据（顺序有意义，特征更独特的在前）
MARKS = [("UPROMO|", "precise"), ("DEDCH", "extras"), ("TERR|", "facts"), ("csTypeMap", "city_states"),
         ("SYNC|", "sync"), ("HSETTLE|", "hints"), ("NODE|", "tree"), ("VISITORS|", "race"),
         ("MAXTURNS|", "overview"), ("CITYTILES|", "cities"), ("NO_THREATS", "threats"), ("LOCKED_TECH|", "tech"),
         ("CIVCITIES|", "diplomacy"), ("NOTIF|", "notifications"), ("RIVAL|", "rivals"), ("AVAIL|", "policies"),
         ("GOV_PROMO|", "governors"), ("UNIQ|", "identity"), ("BELIEF_CLASS_PANTHEON", "pantheon"),
         ('print("UNITS:")', "production"), ("SETTLE|", "settle"), ("DPLOT|", "district"),
         ("GetUpgradeCost", "units")]


class FakeConn(GameLink):
    """只替换最底下收发那一层，上面的回合检查、日志、编号都是真的。"""

    def __init__(self, data=None, broken=()):
        super().__init__()
        self.data = data or lines()
        self.broken = set(broken)
        self.sent: list[tuple[str, str]] = []
        self.my_turn = True
        self.core_busy = 0  # 接下来几次查询游戏都说自己在忙
        self.turn, self.seed = 60, "7"

    def _answer(self, code):
        key = next((k for m, k in MARKS if m in code), None)
        assert key, "没认出来的查询：" + code[:200]
        self.sent.append((key, code))
        if key in self.broken:
            raise TimeoutError(key)
        data = self.data.get(key, [])
        if isinstance(data, dict):  # 按城市分开的可造列表
            # 查询里固定会出现 65536（取低位用），所以首都放最后匹配
            data = next((v for cid, v in sorted(data.items(), reverse=True) if re.search(rf"\b{cid}\b", code)), [])
        return list(data)

    async def _exec(self, state, body, timeout, label):
        if "TICK|" in body:
            return [f"TICK|0|{self.turn}|{int(self.my_turn)}|{int(self.core_busy > 0)}|0|{self.seed}"]
        assert body.startswith(GUARD_HEAD), "有查询没经过回合检查"
        if not self.my_turn:
            return [BUSY]
        if self.core_busy and CORE in body:
            self.core_busy -= 1
            return [CORE]
        return self._answer(body)

    async def disconnect(self):
        pass


def fake_game(data=None, broken=()) -> ReadOnlyGame:
    return ReadOnlyGame(conn=FakeConn(data, broken), skips=Skips())


__all__ = ["lq", "lines", "city", "can_build", "fake_game", "FakeConn"]
