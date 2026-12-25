"""假的游戏连接：按 civ6-mcp 真实查询的输出格式返回原始文本行。

演示数据（mock.py）是整理过的，和真实游戏的原始格式不完全一样；只用它测试会漏掉口径问题。
"""

from civ_mcp import lua as lq

from civ6_advisor.game import ReadOnlyGame
from civ6_advisor.guard import BUSY, GUARD_LUA

CITY = "{id}|{name}|{xy}|{pop}|10.0|{prod}|6.0|5.0|3.0|1.0|{housing}|{am}|{grow}|{item}|{left}|28|200/200|0/0|{targets}||{dist}|100.0|100.0|{loy}|{flip}|3.0|5.0|20||{gar}"


def city(id=65536, name="长沙", xy="20,14", pop=8, prod=12.0, housing=12.0, am=5, grow=6, item="nothing", left=0,
         targets="", dist="", loy=2.0, flip=0, gar=""):
    return CITY.format(**locals())


def lines() -> dict:
    """一局 T60 左右、标准速度、风云变幻规则的原始输出。"""
    return {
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
        "extras": ["TRADE|1|0|0", "ERA|NORMAL|20|1|1"],
        "production": [
            "UNITS:", "UNIT|UNIT_BUILDER|60|5|240", "UNIT|UNIT_ARCHER|60|5|240", "UNIT|UNIT_SETTLER|110|9|440",
            "BUILDINGS:", "BUILDING|BUILDING_LIBRARY|90|8|360", "BUILDING|BUILDING_WALLS|80|7|320",
            "DISTRICTS:", "DISTRICT|DISTRICT_THEATER|60|5|-1", "PROJECTS:", "REPAIRS:"],
        "settle": ["NONE"],
        "district": ["DPLOT|21,15|0|0|0|0|2|2|Plains Hills"],
    }


# 查询文本里的特征 → 对应哪组数据（顺序有意义，特征更独特的在前）
MARKS = [("UPROMO|", "precise"), ("DEDCH", "extras"), ("TERR|", "facts"), ("csTypeMap", "city_states"),
         ("EXPLORE|", "overview"), ("CITYTILES|", "cities"), ("NO_THREATS", "threats"), ("LOCKED_TECH|", "tech"),
         ("CIVCITIES|", "diplomacy"), ("NOTIF|", "notifications"), ("RIVAL|", "rivals"), ("AVAIL|", "policies"),
         ("GOV_PROMO|", "governors"), ("UNIQ|", "identity"), ("BELIEF_CLASS_PANTHEON", "pantheon"),
         ('print("UNITS:")', "production"), ("SETTLE|", "settle"), ("DPLOT|", "district"),
         ("local uid = u:GetID()", "units")]


class FakeConn:
    def __init__(self, data=None, broken=()):
        self.data = data or lines()
        self.broken = set(broken)
        self.sent: list[tuple[str, str]] = []

    def _answer(self, code):
        key = next((k for m, k in MARKS if m in code), None)
        assert key, "没认出来的查询：" + code[:200]
        self.sent.append((key, code))
        if key in self.broken:
            raise TimeoutError(key)
        return list(self.data[key])

    my_turn = True

    async def execute_read(self, code, *a, **kw):
        if GUARD_LUA in code and not self.my_turn:
            return [BUSY]
        if "TICK|" in code:
            return [f"TICK|0|60|{int(self.my_turn)}"]
        assert GUARD_LUA in code, "有查询没经过回合检查"
        return self._answer(code)

    execute_write = execute_read


def fake_game(data=None, broken=()) -> ReadOnlyGame:
    g = ReadOnlyGame()
    g._gs.conn = FakeConn(data, broken)
    g._attach()
    return g


__all__ = ["lq", "lines", "city", "fake_game", "FakeConn"]
