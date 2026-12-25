"""胜利路线：这局打算怎么赢、现在走到第几步、这一步要做到什么、还差多少。

新手最容易卡在中期：知道每回合点什么，不知道为了什么，打到一半就弃局。这里给每条路线分五步，
每步几个能数得清的目标，做到就打勾。选定以后，科技、生产、政策、总督、使者的建议都跟着这条路线走。

前两步（站稳脚跟、铺城）五条路都差不多，所以开局不用想清楚也能玩。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

from civ6_advisor import pace, tree
from civ6_advisor.civs import profile_for
from civ6_advisor.game import Situation
from civ6_advisor.names import type_name

KINDS = ("科技", "文化", "外交", "征服", "宗教")
VICTORY = {"科技": "VICTORY_TECHNOLOGY", "文化": "VICTORY_CULTURE", "征服": "VICTORY_CONQUEST", "宗教": "VICTORY_RELIGIOUS",
           "外交": "VICTORY_DIPLOMATIC"}
MAIN_DISTRICT = {"科技": "CAMPUS", "文化": "THEATER", "外交": "COMMERCIAL_HUB", "征服": "ENCAMPMENT", "宗教": "HOLY_SITE"}
T, C = "TECH_", "CIVIC_"


def studied(sit: Situation, t: str) -> set[str] | None:
    """已经研究的科技（或市政）；没读到返回 None。开局头几回合一项都没有是正常的，再往后就是没读到。"""
    if sit.facts is None:
        return None
    have = sit.facts.techs if t.startswith(T) else sit.facts.civics
    return have if have or sit.overview.turn <= 20 else None


# ------------------------------------------------------------------ 局势里数得出来的东西


class Ctx:
    """算目标时反复要数的东西，一次准备好。"""

    def __init__(self, sit: Situation):
        self.sit, self.o, self.x, self.race = sit, sit.overview, sit.extras, sit.race
        self.turn = pace.std_turn(sit)
        self.n = len(sit.cities)
        self.techs = sit.facts.techs if sit.facts else set()
        self.civics = sit.facts.civics if sit.facts else set()
        self.me = next((r for r in self.x.victory if r.id == self.x.me), None) if self.x else None
        self.met = [r for r in self.x.victory if r.id != self.x.me and r.name] if self.x else []
        self.majors = self.x.majors if self.x else 0
        self.has_xp1 = sit.governors is not None  # 有总督系统，也就有市政广场

    def got(self, t: str) -> bool | None:
        """研究出来没有；读不到返回 None。"""
        known = studied(self.sit, t)
        return None if known is None else t in known

    def with_district(self, d: str) -> list:
        from civ6_advisor.production import _has_district

        return [c for c in self.sit.cities if _has_district(c, "DISTRICT_" + d)]

    def with_building(self, *names: str) -> list:
        from civ6_advisor.buildings import generic

        return [c for c in self.sit.cities if any(generic(b) in names for b in c.buildings or [])]

    def units(self, *keys: str) -> int:
        return sum(1 for u in self.sit.units if any(k in u.unit_type.upper() for k in keys))

    def making(self, *items: str) -> list:
        """正在造它的城。"""
        return [c for c in self.sit.cities if (c.currently_building or "").upper() in items]

    def queued(self, *items: str) -> int:
        return len(self.making(*items))

    @property
    def suzerain(self) -> int | None:
        e = self.sit.envoys
        return None if e is None else sum(1 for s in e.city_states if s.suzerain_id == self.o.player_id)

    @property
    def friends(self) -> int:
        return sum(1 for c in self.sit.diplomacy if any(k in (c.diplomatic_state or "").upper() for k in ("DECLARED_FRIEND", "ALLIED", "ALLIANCE")))

    @property
    def tier(self) -> int | None:
        from civ6_advisor.rules.government import current_tier

        return current_tier(self.sit)

    @property
    def target(self) -> int:
        from civ6_advisor.production import _target

        return _target(self.sit, civ_profile(self.sit))


# ------------------------------------------------------------------ 目标、步骤、路线


@dataclass(frozen=True)
class Goal:
    id: str
    text: str  # 「学院区」这样的短语，或者一整句
    have: Callable[[Ctx], float | bool | None]  # 现在多少；True/False 是做没做到；None 是读不到
    how: str  # 怎么做
    need: Callable[[Ctx], int] | int = 1
    lack: Callable[[Ctx], list] | None = None  # 哪几座城还缺
    unit: str = ""  # 数量单位：座、个
    must: bool = True  # 没做到就不算走完这一步
    until: float = 999  # 过了这个回合（标准速度）就不再催
    when: Callable[[Ctx], bool] | None = None  # 什么情况下才有这个目标
    node: str = ""  # 对应的科技或市政，界面上补一句还差几项、几回合
    first: str = ""  # 要先有哪项科技或市政才能动手
    note: Callable[[Ctx], str] | None = None  # 没做到时补一句具体的：最难追的是谁、离哪个城邦最近
    item: str = ""  # 对应生产列表里的哪一样，正在造的话说一声


@dataclass(frozen=True)
class Stage:
    name: str
    start: int  # 标准速度第几回合左右进入
    why: str
    goals: tuple[Goal, ...]
    skip: str = ""  # 这一步先不用管什么


@dataclass(frozen=True)
class Route:
    kind: str
    win: str  # 怎么才算赢
    fit: str  # 适合谁
    stages: tuple[Stage, ...]
    keys: tuple[tuple[str, str], ...]  # 路上的关键科技和市政，按先后；(类型, 有什么用)


def _share(least: int, part: float) -> Callable[[Ctx], int]:
    return lambda x: max(least, math.ceil(x.n * part))


# 区域和建筑 → 要先有哪项科技或市政
FIRST = {
    "CAMPUS": T + "WRITING", "THEATER": C + "DRAMA_POETRY", "COMMERCIAL_HUB": T + "CURRENCY", "INDUSTRIAL_ZONE": T + "APPRENTICESHIP",
    "HOLY_SITE": T + "ASTROLOGY", "ENCAMPMENT": T + "BRONZE_WORKING", "SPACEPORT": T + "ROCKETRY", "LIBRARY": T + "WRITING",
    "UNIVERSITY": T + "EDUCATION", "RESEARCH_LAB": T + "CHEMISTRY", "AMPHITHEATER": C + "DRAMA_POETRY", "MUSEUM_ART": C + "HUMANISM",
    "TEMPLE": C + "THEOLOGY", "FACTORY": T + "INDUSTRIALIZATION", "GOVERNMENT": C + "STATE_WORKFORCE", "POTALA_PALACE": T + "ASTRONOMY",
    "STATUE_LIBERTY": C + "CIVIL_ENGINEERING",
}


def district(d: str, how: str, least: int = 1, part: float = 0.0, must: bool = True) -> Goal:
    from civ6_advisor.names import DISTRICTS

    def lack(x: Ctx) -> list:
        have = x.with_district(d)
        return sorted((c for c in x.sit.cities if c not in have), key=lambda c: -c.population)

    return Goal(d.lower(), DISTRICTS[d], lambda x: len(x.with_district(d)), how, _share(least, part), lack, "座", must, first=FIRST.get(d, ""), item="DISTRICT_" + d)


def building(b: str, d: str, how: str, least: int = 1, part: float = 0.0, must: bool = True, also: tuple[str, ...] = ()) -> Goal:
    from civ6_advisor.names import BUILDINGS

    def lack(x: Ctx) -> list:
        have = x.with_building(b, *also)
        return [c for c in x.with_district(d) if c not in have]

    return Goal(b.lower(), BUILDINGS[b], lambda x: len(x.with_building(b, *also)), how, _share(least, part), lack, "座", must, first=FIRST.get(b, ""), item="BUILDING_" + b)


def know(t: str, what: str, how: str = "", must: bool = True) -> Goal:
    """研究出某一项。{name} 换成游戏里的名字。"""
    return Goal(t.lower(), f"研究出「{{name}}」：{what}", lambda x: x.got(t), how or "跟着科技市政的推荐走就会经过它。", must=must, node=t)


def grow(n: int, until: float = 130) -> Goal:
    """城市数。文明自己的目标更少就按它的来。"""
    return Goal("cities", "城市", lambda x: x.n,
                "首都和人口 2 以上的城继续出开拓者，金币够就直接买。插「殖民」政策卡造得更快；马格努斯升到「供给」后出开拓者不掉人口。附近没好地方了就算了。",
                lambda x: max(3, min(n, x.target + (1 if n >= 6 else 0))), unit="座", until=until, note=_on_the_way)


def _on_the_way(x: Ctx) -> str:
    n = x.units("SETTLER") + x.queued("UNIT_SETTLER")
    return f"还有 {n} 个开拓者在路上" if n else ""


def army(n: int, how: str, must: bool = True) -> Goal:
    def have(x: Ctx) -> int:
        from civ6_advisor.production import army_size

        return army_size(x.sit)

    return Goal("army", "能打的陆军", have, how, n, unit="个", must=must)


def _tier(n: int, how: str) -> Goal:
    name = {1: "第一个正式政体", 2: "二级政体", 3: "三级政体"}[n]
    return Goal(f"gov{n}", name, lambda x: None if x.tier is None else x.tier >= n, how, node={1: C + "POLITICAL_PHILOSOPHY", 3: C + "CLASS_STRUGGLE"}.get(n, ""))


SAFE = Stage("站稳脚跟", 1, "开局就三件事：看清周围有什么，别被蛮族打死，尽快有第二座城。", (
    Goal("city1", "建好首都", lambda x: x.n >= 1, "开拓者原地或走一两格就建城，挨着河最好。晚一回合就少一回合产出。"),
    Goal("scout", "派侦察兵探路", lambda x: x.units("SCOUT") + x.queued("UNIT_SCOUT") > 0 or bool(x.o.total_land and x.o.explored_land / x.o.total_land >= 0.12),
         "首都第一个就造侦察兵，出来后让它自动探索。能捡部落村庄，先遇见城邦还送使者。", must=False, until=50),
    army(2, "再造一个投石兵或勇士。蛮族通常十几回合后就会来骚扰，家里没兵会丢建造者。", must=False),
    Goal("city2", "有第二座城，在路上的开拓者也算", lambda x: x.n + x.units("SETTLER") + x.queued("UNIT_SETTLER") >= 2,
         "首都长到 2 人口就造开拓者。落城挑靠河、有奢侈品、离首都 4 到 6 格的地方。"),
), "奇观、军营先别碰，这时候生产力不够。")

WIDE = Stage("铺城", 30, "城的数量决定你能有多少学院、多少商路。前 80 回合多一座城，比多一座奇观有用得多。", (
    grow(5),
    _tier(1, "市政一路推到「政治哲学」。和平发展选古典共和，要打仗选寡头。"),
    Goal("monument", "纪念碑", lambda x: len(x.with_building("MONUMENT")), "新城落下先造它：前期文化主要靠它，还稳忠诚度。", 2,
         lambda x: [c for c in x.sit.cities if c not in x.with_building("MONUMENT")], "座", must=False, until=100),
    Goal("trade", "开出第一条商路", lambda x: x.units("TRADER") > 0 or bool(x.x and (x.x.trade_active or 0) > 0),
         "推「对外贸易」市政后造一个商人。商路的收益归出发的那座城：从新城跑去区域最多的大城，新城每回合多几点粮食和生产力，路上还顺便修路。", must=False),
    Goal("pantheon", "选好万神殿", lambda x: bool(x.o.our_religion) or (None if x.sit.pantheon is None else bool(x.sit.pantheon.has_pantheon)),
         "攒够信仰就能选（标准速度 25 点）。还没有就插「君主崇拜」政策卡，或者造神社、圣地。", must=False, until=120),
), "奇观先别抢；没有城墙的近邻可以打，有城墙的先别打。")


def _wide(*extra: Goal) -> Stage:
    return Stage(WIDE.name, WIDE.start, WIDE.why, (WIDE.goals[0], WIDE.goals[1], *extra, *WIDE.goals[2:]), WIDE.skip)


HUBS = Goal("hubs", "商业中心或港口", lambda x: len({c.city_id for d in ("COMMERCIAL_HUB", "HARBOR") for c in x.with_district(d)}),
            "每座城造好其中一个，再加市场或灯塔，就多一条商路。挨着河的格子放商业中心最好。", 2, unit="座", must=False)
PLAZA = Goal("plaza", "市政广场", lambda x: bool(x.with_district("GOVERNMENT")),
             "全国只能造一座。放在首都或城市中间，旁边的区域都会多拿相邻加成，还送一个总督头衔。", must=False, when=lambda x: x.has_xp1, first=FIRST["GOVERNMENT"],
             item="DISTRICT_GOVERNMENT")
ROUTES_FULL = Goal("routes", "商路跑满", lambda x: None if not x.x or not x.x.trade_capacity or x.x.trade_active is None or x.x.trade_active < 0 else x.x.trade_active,
                   "有空位就造商人。想扶新城，就让商人从新城出发去首都；想要金币，去别国或者城邦。", lambda x: x.x.trade_capacity if x.x and x.x.trade_capacity else 1, unit="条", must=False)
FACTORY = Goal("factory", "工业区里的工厂", lambda x: len(x.with_building("FACTORY", "ELECTRONICS_FACTORY")),
               "先工作坊再工厂。工厂的生产力能分给 6 格内别的城，后面造什么都快。", 1, unit="座", first=FIRST["FACTORY"], item="BUILDING_FACTORY")


# ---------------- 科技


def _launches(x: Ctx) -> int | None:
    return sum(1 for p in x.race.launches if p.done) if x.race and x.race.launches else None


def _flight(x: Ctx) -> float | None:
    return x.me.science if x.me else None


SCIENCE = Route("科技", "造宇航中心，把几个太空项目一个个做完就赢（风云变幻里还要等飞船飞到）。", "步骤最清楚，不打仗也能赢，第一局最推荐。", (
    SAFE,
    _wide(district("CAMPUS", "研究「书写」后给人口 3 以上的城放学院区，挑挨着山的格子。")),
    Stage("搭起科技引擎", 80, "科技从学院区来。这一步让大多数城都有学院区和图书馆，再推到大学。", (
        district("CAMPUS", "到「城市」页看哪座城空着，放学院区。挨着山、雨林最好；没有好位置也要造。", 3, 0.6),
        building("LIBRARY", "CAMPUS", "有学院区的城先补图书馆，便宜，回本快。", 3, 0.5),
        grow(7),
        know(T + "EDUCATION", "能造大学"),
        HUBS, PLAZA, ROUTES_FULL,
    ), "剧院广场有一两座就够；奇观只造 10 回合左右能完工的。"),
    Stage("进入现代", 140, "大学和研究实验室让科技翻几倍。工业区和工厂也要跟上：后面的太空项目很吃生产力，两样缺一样都卡住。", (
        building("UNIVERSITY", "CAMPUS", "有图书馆的城都补大学。生产力低的城用金币买更快。", 3, 0.5),
        district("INDUSTRIAL_ZONE", "放在矿山、采石场、引水渠旁边。先给准备发射飞船的那座城造。", 2),
        FACTORY,
        know(T + "CHEMISTRY", "能造研究实验室"),
        building("RESEARCH_LAB", "CAMPUS", "大学后面就是它，通了电科技更多，附近要有发电厂或水坝。", 3, 0.4),
        _tier(3, "推到「阶级斗争」就能换共产主义，科技路线最常用；和平发展推「选举权」换民主也行。"),
        know(T + "ROCKETRY", "能造宇航中心和第一个太空项目"),
    ), "别分心抢宗教和文化；打仗只防守。军队也要升级，别让人看着好欺负。"),
    Stage("上太空", 230, "太空项目只能在有宇航中心的城里做，一个接一个。放在生产力最高的城，别的城继续出科技。", (
        district("SPACEPORT", "要放在平地上，丘陵不行。放在生产力最高的城，马上开工。"),
        Goal("launch", "太空项目", _launches, "宇航中心那座城一直造太空项目，别插别的。留着的树这时候砍，大工程师这时候用。",
             lambda x: len(x.race.launches) if x.race and x.race.launches else 4, unit="个", first=FIRST["SPACEPORT"]),
        know(T + "OFFWORLD_MISSION", "能造激光站，让飞船飞得快一倍", "在远征出发前就研究好，出发后马上造激光站，能省二十多回合。", must=False),
        Goal("flight", "飞船飞了多远", _flight, "每回合飞 1 光年。每造好一座激光站，每回合多飞 1 光年；多一座宇航中心就能同时造两座。",
             lambda x: x.me.science_need if x.me and x.me.science_need else 50, unit="光年",
             when=lambda x: bool(x.me and x.me.science_need >= 20 and _launches(x) == len(x.race.launches if x.race else ()))),
    ), "别再开新城、别造奇观。派间谍守着宇航中心，AI 会来搞破坏。"),
), ((T + "WRITING", "学院区"), (T + "CURRENCY", "商业中心"), (T + "APPRENTICESHIP", "工业区，矿山多 1 生产力"), (T + "EDUCATION", "大学"),
    (T + "INDUSTRIALIZATION", "工厂"), (T + "CHEMISTRY", "研究实验室"), (T + "ROCKETRY", "宇航中心和第一个太空项目"),
    (T + "SATELLITES", "登月"), (T + "NANOTECHNOLOGY", "火星项目"), (T + "SMART_MATERIALS", "系外行星远征"), (T + "OFFWORLD_MISSION", "激光站"),
    (C + "POLITICAL_PHILOSOPHY", "第一个正式政体"), (C + "RECORDED_HISTORY", "「自然哲学」卡：学院区相邻加成翻倍"), (C + "FEUDALISM", "「农奴制」卡：建造者多 2 次"),
    (C + "EXPLORATION", "商人共和国"), (C + "THE_ENLIGHTENMENT", "「理性主义」卡：学院区建筑加成"), (C + "CLASS_STRUGGLE", "共产主义")))


# ---------------- 文化


def _open_borders(x: Ctx) -> int | None:
    return sum(1 for v in x.race.visitors if v.open_borders) if x.race and x.race.visitors else None


def _partners(x: Ctx) -> int | None:
    return sum(1 for v in x.race.visitors if v.route) if x.race and x.race.visitors else None


def _known(x: Ctx) -> int:
    return max(1, len(x.race.visitors) if x.race else 1)


def _without(attr: str) -> Callable[[Ctx], list]:
    """遇见的文明里，还没通商路（route）或者没开放边境（open_borders）的。"""
    def lack(x: Ctx) -> list:
        miss = {v.id for v in x.race.visitors if not getattr(v, attr)} if x.race else set()
        return [r for r in x.met if r.id in miss]

    return lack


def _hardest(x: Ctx) -> str:
    r = max((r for r in x.met), key=lambda r: r.stay, default=None)
    return f"最难追的是{r.name}，它有 {r.stay} 个国内游客" if r and r.stay >= rival_stay(x) else "最难追的那家还没遇见"


CULTURE = Route("文化", "来你这里的外国游客，比每个别国自己的国内游客都多，就赢。", "不用打仗，巨作、奇观、国家公园都算数；规则比科技绕一点。", (
    SAFE,
    _wide(district("THEATER", "推「戏剧与诗歌」后给人口 3 以上的城放剧院广场，挨着奇观最好。")),
    Stage("搭起文化引擎", 80, "剧院广场给文化、给大作家和大艺术家点数，也是以后放巨作的地方。文化高还能抬高自己的国内游客，防别人用文化赢。", (
        district("THEATER", "给还没有的城放剧院广场。挨着奇观、娱乐中心加成高。", 3, 0.6),
        building("AMPHITHEATER", "THEATER", "剧院广场的第一座建筑，能放大作家的作品。", 2, 0.4),
        district("CAMPUS", "科技也不能落下，后面的旅游加成有一半在科技树上。", 2),
        grow(6),
        know(C + "HUMANISM", "能造博物馆"),
        HUBS, PLAZA,
    ), "军营可以不造；奇观可以多看两眼，它们自带旅游。"),
    Stage("让人愿意来", 140, "旅游从巨作、奇观、文物和国家公园来，对方开放边境、有商路各多 25%。", (
        building("MUSEUM_ART", "THEATER", "艺术博物馆放画和雕塑，考古博物馆放文物，两种都要。", 3, 0.4, also=("MUSEUM_ARTIFACT",)),
        Goal("partners", "通了商路的文明", _partners, "给每个文明至少派一条商路。有商路，对那个文明的旅游多 25%。", _known, _without("route"), "个"),
        Goal("borders", "向你开放边境的文明", _open_borders, "外交界面里要「开放边境」，关系好的直接给，不好的花点金币。旅游多 25%。", _known,
             _without("open_borders"), "个"),
        know(C + "NATURAL_HISTORY", "能造考古学家挖文物"),
        know(T + "PRINTING", "大作家的作品旅游翻倍", must=False),
        know(C + "CONSERVATION", "能用信仰买自然学家建国家公园"),
    ), "少打仗：打起来对方会关边境、断商路。信仰别乱花，留着买自然学家和摇滚乐队。"),
    Stage("冲过线", 230, "盯住国内游客最多的那个文明，你的来访游客超过它就赢。", (
        know(T + "COMPUTERS", "旅游 +25%"),
        know(C + "COLD_WAR", "能用信仰买摇滚乐队"),
        Goal("visitors", "来访游客", lambda x: x.me.visitors if x.me else None,
             "信仰全花掉：国家公园对所有文明都有用，摇滚乐队专门派去国内游客最多的那个文明。", lambda x: rival_stay(x) + 1, unit="人", note=_hardest),
        know(C + "ENVIRONMENTALISM", "旅游 +25%", must=False),
    ), "别再铺新城，新城要很久才有旅游。"),
), ((T + "WRITING", "学院区"), (T + "CURRENCY", "商业中心"), (T + "EDUCATION", "大学"), (T + "PRINTING", "大作家的作品旅游翻倍"), (T + "FLIGHT", "改良设施的文化也算旅游"),
    (T + "RADIO", "海滨度假村、广播中心"), (T + "COMPUTERS", "旅游 +25%"),
    (C + "POLITICAL_PHILOSOPHY", "第一个正式政体"), (C + "DRAMA_POETRY", "剧院广场"), (C + "HUMANISM", "博物馆"), (C + "NATURAL_HISTORY", "考古学家"),
    (C + "CONSERVATION", "国家公园"), (C + "COLD_WAR", "摇滚乐队"), (C + "SOCIAL_MEDIA", "「在线社区」卡：对有商路的文明旅游 +50%"), (C + "ENVIRONMENTALISM", "旅游 +25%")))


def rival_stay(x: Ctx) -> int:
    """别国里最多的国内游客数。"""
    return max((r.stay for r in x.x.victory if r.id != x.x.me), default=0) if x.x else 0


# ---------------- 外交


def _points(need: int, how: str) -> Goal:
    return Goal("points", "外交胜利点", lambda x: x.me.diplomatic if x.me else None, how, need, unit="点")


def _nearest_state(x: Ctx) -> str:
    """离当上宗主国最近的城邦。"""
    e, me = x.sit.envoys, x.o.player_id
    rest = [s for s in e.city_states if s.suzerain_id != me and s.can_send_envoy] if e else []
    if not rest:
        return ""
    s = max(rest, key=lambda s: (s.envoys_sent, s.suzerain_id < 0))
    return f"最近的是{s.name}，再派 {3 - s.envoys_sent} 个使者" if s.envoys_sent < 3 else f"最近的是{s.name}，使者要比{s.suzerain_name}多"


def _suzerain(n: int) -> Goal:
    return Goal("suzerain", "当宗主国的城邦", lambda x: x.suzerain,
                "使者先凑满 3 个，再保证比别人多。每当一个城邦的宗主国，每回合就多 1 点外交支持。", n, unit="个", note=_nearest_state)


DIPLOMACY = Route("外交", "攒够 20 个外交胜利点就赢。", "和平发展、多当城邦的宗主国就行；要到后期才赢得了。", (
    SAFE,
    _wide(district("COMMERCIAL_HUB", "研究「货币」后放商业中心，挨着河加成高。金币多了好交朋友。")),
    Stage("交朋友", 80, "外交支持是投票用的钱，主要来自当宗主国、结盟和高级政体。", (
        _suzerain(2),
        HUBS,
        district("CAMPUS", "科技别落下，后面有一座奇观和一项科技直接给点数。", 2),
        grow(6),
        Goal("friends", "宣布友谊或结盟的文明", lambda x: x.friends, "对方是笑脸时就能宣布友谊，朋友不会打你；再往后能结盟，每个盟友都给外交支持。", 1, unit="个"),
        PLAZA, ROUTES_FULL,
    ), "别主动宣战：打仗会攒不满，每回合扣外交支持。"),
    Stage("攒点数", 140, "世界议会每 30 回合开一次，投中结果就有点数；援助请求和竞赛拿第一也有。", (
        _suzerain(4),
        _points(8, "每次议会每个决议都投：第一票免费。猜多数会选什么，跟着投就能拿点。有援助请求就捐金币。"),
        Goal("potala", "布达拉宫", lambda x: bool(x.with_building("POTALA_PALACE")), "造好送 1 点，还多一个外交槽。要放在挨着山的丘陵上。", must=False, first=FIRST["POTALA_PALACE"],
             item="BUILDING_POTALA_PALACE"),
        know(C + "CIVIL_ENGINEERING", "能造自由女神像（造好送 4 点）"),
        Goal("liberty", "自由女神像", lambda x: bool(x.with_building("STATUE_LIBERTY")),
             "造好送 4 点，是最大的一笔。要放在又挨着港口、又挨着陆地的浅海格子上。可以造到只差一回合停下，等点数够了再完工。", first=FIRST["STATUE_LIBERTY"],
             item="BUILDING_STATUE_LIBERTY"),
    ), "外交支持别卖，留着后面投票。"),
    Stage("最后几票", 230, "现代以后议会会出现直接加减外交胜利点的决议。快赢时别人会一起投票扣你的分，所以最后几点要一口气拿到。", (
        _points(20, "议会里把外交支持花在「外交胜利」那条决议上，投自己加分。还差 4 点以内时，把留着的自由女神像完工，或者一次议会里多投中几个决议。"
                    "眼看要被投票扣分时，也可以跟着投扣自己，投中了能拿回 1 点。"),
    ), "别打仗，别占别国首都。"),
), ((T + "WRITING", "学院区"), (T + "CURRENCY", "商业中心"), (T + "EDUCATION", "大学"), (T + "ASTRONOMY", "布达拉宫"), (T + "INDUSTRIALIZATION", "工厂"),
    (T + "SEASTEADS", "送 1 点外交胜利点"),
    (C + "POLITICAL_PHILOSOPHY", "第一个正式政体"), (C + "RECORDED_HISTORY", "「自然哲学」卡"), (C + "CIVIL_SERVICE", "可以结盟"), (C + "EXPLORATION", "商人共和国"),
    (C + "CIVIL_ENGINEERING", "自由女神像"), (C + "SUFFRAGE", "民主"), (C + "GLOBAL_WARMING_MITIGATION", "送 1 点外交胜利点")))


# ---------------- 征服

SIEGE = ("CATAPULT", "TREBUCHET", "BOMBARD", "ARTILLERY", "BATTERING_RAM", "SIEGE_TOWER", "BOMBER")


def _captured(x: Ctx) -> int | None:
    return max(0, x.x.capitals - 1) if x.x and x.x.majors else None


def _siege(n: int) -> Goal:
    return Goal("siege", "攻城用的单位", lambda x: x.units(*SIEGE),
                "有城墙的城，近战直接打几乎不掉血。前期用攻城槌配剑士，后面用投石机、射石炮、火炮。", n, unit="个")


CONQUEST = Route("征服", "拿下每个文明最初的首都就赢，不用占光所有城。", "要一直打仗，操作多；邻居近、文明擅长打仗时选它。小地图好打得多。", (
    SAFE,
    _wide(army(4, "先攒弓箭手，两三个近战在前面挡。插「斯巴达教育」造得更快。", must=False)),
    Stage("打下第一个邻居", 70, "越早打越容易：对方还没有城墙、兵也少。拿下的城等于白送你几十回合的建设。", (
        army(6, "弓箭手（以后升弩手）是主力，近战负责最后一下占城。兵到齐了再宣战。"),
        _siege(1),
        Goal("capitals", "拿下的别国首都", _captured, "挑最近、军力最弱的邻居。先打掉它的兵，再围城，最后近战进城。", 1, unit="座"),
        district("CAMPUS", "科技落后就打不动了，边打边补学院区。", 2),
    ), "奇观别造；同时只打一家。"),
    Stage("一个接一个", 130, "打完一家马上换下一家，趁单位领先一个时代的时候推进。", (
        Goal("capitals", "拿下的别国首都", _captured, "占城以后派总督、留驻军，不然会因为忠诚度丢掉。停战 10 回合后换下一家。",
             lambda x: max(2, math.ceil((x.majors - 1) / 2)), unit="座"),
        _siege(2),
        know(C + "NATIONALISM", "两个同种单位能合成军团，战斗力大涨"),
        building("UNIVERSITY", "CAMPUS", "保持科技领先，单位才能领先。", 2),
        FACTORY,
    ), "占的小城没用可以夷平，省得宜居度被拖垮。"),
    Stage("最后几座首都", 220, "海那边的首都最费时间，提前造运输用的船和飞机。", (
        know(T + "STEEL", "火炮，射程 2，打城墙很快"),
        know(T + "ADVANCED_FLIGHT", "轰炸机，几回合就能打光城防", must=False),
        Goal("capitals", "拿下的别国首都", _captured, "只打首都，绕开别的城。飞机或火炮打掉城防，近战或坦克冲进去占领。", lambda x: max(1, x.majors - 1), unit="座"),
    ), "别管产出了，全力造兵、买兵。"),
), ((T + "ARCHERY", "弓箭手"), (T + "BRONZE_WORKING", "看见铁，军营"), (T + "IRON_WORKING", "剑士"), (T + "ENGINEERING", "投石机"), (T + "MACHINERY", "弩手"),
    (T + "METAL_CASTING", "射石炮"), (T + "BALLISTICS", "野战炮"), (T + "STEEL", "火炮"), (T + "ADVANCED_FLIGHT", "轰炸机"),
    (C + "POLITICAL_PHILOSOPHY", "寡头政体：近战 +4"), (C + "FEUDALISM", "「封建契约」卡，造兵更快"), (C + "MERCENARIES", "「职业军队」卡：升级便宜一半"), (C + "NATIONALISM", "军团"),
    (C + "MOBILIZATION", "军队"), (C + "TOTALITARIANISM", "法西斯主义：全军 +5")))


# ---------------- 宗教

FAITH = Route("宗教", "让每个文明都有一半以上的城信你的宗教就赢。", "要很早就创立宗教；AI 不太会防，难度低的时候其实挺快。", (
    SAFE,
    _wide(district("HOLY_SITE", "研究「占星术」后马上放圣地，挨着山、自然奇观最好。圣地是抢宗教名额的唯一办法。"),
          Goal("religion", "创立宗教", lambda x: bool(x.o.our_religion), "有圣地后每回合攒大预言家点数，还可以插「启示」卡、做圣地项目加速。名额先到先得。")),
    Stage("攒信仰", 80, "宗教单位都用信仰买，先把信仰产出做起来。", (
        district("HOLY_SITE", "每座城都放圣地，挨着山、树林、自然奇观。", 3, 0.5),
        building("TEMPLE", "HOLY_SITE", "有神庙才能买使徒。先神社再神庙。", 2),
        Goal("converted", "信你宗教的文明（含自己）", lambda x: x.x.converted if x.x and x.x.majors else None,
             "先传没有自己宗教的邻居，传教士就够。一座城一座城来，挑人口少的。", 2, unit="个"),
        grow(5),
        district("CAMPUS", "科技别落太多，免得被人打。", 1, must=False),
    ), "奇观里只有圣索菲亚大教堂、圣米歇尔山值得看。"),
    Stage("往外传", 130, "对方也有宗教时传教士不够用，要靠使徒打掉它的宗教单位：每打掉一个，附近的城都会倒向你。", (
        Goal("apostle", "使徒", lambda x: x.units("APOSTLE"), "四五个一起走，别单个送。晋升优先选加神学战斗力的，其次选能清掉别的宗教的。", 3, unit="个", until=400),
        Goal("converted", "信你宗教的文明（含自己）", lambda x: x.x.converted if x.x and x.x.majors else None,
             "一个一个来，先拿下离得近、信仰产出低的。", lambda x: max(2, math.ceil(x.majors / 2)), unit="个"),
        building("TEMPLE", "HOLY_SITE", "多几座城能买使徒，前线补得快。", 3, must=False),
        know(C + "REFORMED_CHURCH", "神权政治：信仰买东西便宜 15%", must=False),
    ), "自己的圣城留一两个使徒或审判官守着。"),
    Stage("最后一家", 200, "最难的通常是创立了自己宗教的那家。先把它周围的城都转过来，再集中打它的圣城。", (
        Goal("converted", "信你宗教的文明（含自己）", lambda x: x.x.converted if x.x and x.x.majors else None,
             "信仰全花在使徒上，十来个一起进去。跟它开战的话，普通军队也能直接踩掉它的宗教单位。", lambda x: max(2, x.majors), unit="个"),
    ), "别的都不用管，信仰一到手就花。"),
), ((T + "ASTROLOGY", "圣地"), (T + "WRITING", "学院区"), (T + "CURRENCY", "商业中心"), (T + "EDUCATION", "大学"),
    (C + "MYSTICISM", "「启示」卡：大预言家点数 +2"), (C + "POLITICAL_PHILOSOPHY", "第一个正式政体"), (C + "THEOLOGY", "神庙"), (C + "REFORMED_CHURCH", "神权政治")))

ROUTES: dict[str, Route] = {r.kind: r for r in (SCIENCE, CULTURE, DIPLOMACY, CONQUEST, FAITH)}


# ------------------------------------------------------------------ 推荐走哪条

EASE = {"科技": 4, "文化": 1, "外交": 1, "征服": -4, "宗教": -2}  # 对新手来说好不好走完


def civ_profile(sit: Situation):
    """这个文明自己的倾向，不看选了哪条路线。"""
    return profile_for(sit.civ.civ_type, sit.civ.leader_type) if sit.civ else None


def why_not(sit: Situation, kind: str) -> str:
    """这局走不了这条路的原因；能走就是空。"""
    x, o = sit.extras, sit.overview
    if kind == "外交" and sit.race and sit.race.launches and not any("EXOPLANET" in p.type for p in sit.race.launches):
        return "这个版本没有外交胜利，风云变幻才有。"
    if x is not None and x.victory_on and VICTORY[kind] not in x.victory_on:
        return "这局没有开这种胜利方式。"
    if kind == "宗教" and not o.our_religion:
        prof = civ_profile(sit)
        if prof is not None and prof.religion == "不能":
            return f"{prof.name}不能创立宗教。"
        if o.religions_max and o.religions_founded >= o.religions_max:
            return "宗教名额已经被抢光了。"
        if pace.std_turn(sit) > 110:
            return "到现在还没创立宗教，来不及了。"
    return ""


def possible(sit: Situation, kind: str) -> bool:
    """这局还能不能走这条路。"""
    return not why_not(sit, kind)


def fits(sit: Situation) -> list[tuple[str, float]]:
    """每条能走的路线合适不合适，从高到低。文明擅长的加分，好不好走完也算进去。"""
    prof = civ_profile(sit)
    focus = prof.focus if prof else ()
    out = []
    for k in KINDS:
        if not possible(sit, k):
            continue
        rank = focus.index(k) if k in focus else None
        s = {None: 4, 0: 10, 1: 7}.get(rank, 6) + EASE[k]
        if k == "宗教" and prof is not None and prof.religion == "必需":
            s += 1
        out.append((k, s))
    return sorted(out, key=lambda v: (-v[1], focus.index(v[0]) if v[0] in focus else 9, KINDS.index(v[0])))  # 一样合适时，文明更擅长的在前


def recommend(sit: Situation) -> str:
    best = fits(sit)
    return best[0][0] if best else "科技"


def why_this(sit: Situation, kind: str) -> str:
    """为什么推荐这条。"""
    prof = civ_profile(sit)
    r = ROUTES[kind]
    if prof is None:
        return r.fit
    if kind in prof.focus[:2]:
        return f"{prof.name}擅长{kind}。{r.fit}"
    if prof.focus and prof.focus[0] == "征服":
        return f"{prof.name}更擅长打仗，但一路打到底对新手太累：可以先吃掉近的邻居，再走科技。{r.fit}"
    return r.fit


# ------------------------------------------------------------------ 走到哪了


@dataclass
class GoalState:
    goal: Goal
    text: str
    done: bool | None  # None = 读不到
    have: float | None = None  # 有数量的目标才有
    need: int | None = None
    lack: list[str] = field(default_factory=list)  # 还缺的城
    extra: str = ""  # 「还差 3 项，约 12 回合」
    waiting: bool = False  # 要先研究别的，或者已经在造了：现在不用管它
    far: bool = False  # 还要研究很久的科技市政：等的时候先做别的

    @property
    def count(self) -> str:
        """「3/5 座」；做没做到这种没有数量的返回空。"""
        return "" if self.have is None or self.need is None else f"{self.have:.0f}/{self.need} {self.goal.unit}".rstrip()

    @property
    def line(self) -> str:
        return f"{self.text} {self.count}".rstrip()


@dataclass
class KeyState:
    """通往一个关键科技或市政的路。"""

    type: str
    name: str
    use: str
    steps: int
    turns: int | None
    first: str  # 路上现在就能研究的那一项（类型名）
    path: list[str] = field(default_factory=list)
    vague: str = ""  # 未来时代的科技前置每局随机，说不准还差几项：这里写该怎么说


@dataclass
class View:
    route: Route
    index: int  # 第几步，从 0 开始
    goals: list[GoalState]
    owed: list[GoalState]  # 前面几步还欠着、现在补也值得的
    eta: pace.Eta | None

    @property
    def stage(self) -> Stage:
        return self.route.stages[self.index]

    @property
    def next(self) -> GoalState | None:
        """现在最该做的一个目标：先补欠下的，再按顺序来。要等的往后放：总有一件现在就能动手的事。"""
        todo = [g for g in (*(g for g in self.owed if g.goal.must), *(g for g in self.goals if g.goal.must), *self.owed, *self.goals) if g.done is False]
        return min(todo, key=lambda g: (g.waiting, g.far), default=None)

    @property
    def step(self) -> str:
        return f"第 {self.index + 1} 步，共 {len(self.route.stages)} 步"


def _state(g: Goal, x: Ctx) -> GoalState | None:
    if g.when is not None and not g.when(x):
        return None
    try:
        v = g.have(x)
        need = g.need(x) if callable(g.need) else g.need
    except Exception:  # noqa: BLE001  少读到一项数据不能让整页出不来
        v, need = None, 1
    text = g.text
    s = GoalState(g, text, None)
    if isinstance(v, bool) or v is None:
        s.done = v
    else:
        s.have, s.need, s.done = v, need, v >= need
    if g.node:
        s.text = text.replace("{name}", type_name(g.node, x.sit))
        if s.done is False and (k := distance(x.sit, g.node)):
            s.extra, s.far = _how_far(k), (k.turns or 99) > LONG
    if s.done is False and g.first and x.got(g.first) is False:
        s.waiting = True
        s.extra = f"先要研究「{type_name(g.first, x.sit)}」，{distance_text(x.sit, g.first) or '还没到'}"
    elif s.done is False and g.lack is not None:
        s.lack = [c.name for c in g.lack(x)]
    if s.done is False and g.item and (busy := x.making(g.item)):
        s.extra = f"{'、'.join(c.name for c in busy[:3])}正在造"
        s.lack = [n for n in s.lack if n not in {c.name for c in busy}]
        s.waiting = s.have is None or s.have + len(busy) >= s.need
    if s.done is False and g.note is not None and not s.extra:
        s.extra = g.note(x)
    return s


def stages(sit: Situation, kind: str) -> tuple[int, list[list[GoalState]]]:
    """（现在在第几步，每一步的目标做到没有）。"""
    x, r = Ctx(sit), ROUTES[kind]
    all_ = [[s for g in st.goals if (s := _state(g, x)) is not None] for st in r.stages]
    by_turn = max(i for i, st in enumerate(r.stages) if x.turn >= st.start or i == 0)
    reached = next((i for i, gs in enumerate(all_) if any(s.goal.must and s.done is False for s in gs)), len(all_) - 1)
    return max(by_turn, reached), all_


def view(sit: Situation, kind: str | None = None) -> View:
    kind = kind or sit.route or recommend(sit)
    i, all_ = stages(sit, kind)
    turn = pace.std_turn(sit)
    now_ids = {s.goal.id for s in all_[i]}
    owed, seen = [], set()
    for gs in reversed(all_[:i]):  # 同一个目标前后几步都有时，只看最近那一步的要求
        for s in gs:
            if s.done is False and turn <= s.goal.until and s.goal.id not in now_ids | seen:
                owed.append(s)
            seen.add(s.goal.id)
    owed.sort(key=lambda s: not s.goal.must)
    return View(ROUTES[kind], i, all_[i], owed, pace.eta(sit, kind))


# ------------------------------------------------------------------ 离关键科技还有多远


def distance(sit: Situation, t: str) -> KeyState | None:
    """去某一项还差几项、几回合。已经有了、或者这个版本没有它，返回 None。"""
    have = studied(sit, t)
    if have is None or t in have:
        return None
    tr = tree.of(sit)
    opts = [o.tech_type for o in sit.tech.available_techs] + [o.civic_type for o in sit.tech.available_civics] if sit.tech else []
    p = tr.path(t, have, set(opts))
    if p is None:
        return None
    turns = None
    if tr.real:
        n = pace.turns_to_earn(sit, "sci" if t.startswith(T) else "cul", p.left)
        turns = max(1, math.ceil(n)) if n < 500 else None
    first = next((s for s in p.steps if s in opts), p.steps[0] if p.steps else "")
    k = KeyState(t, type_name(t, sit), "", p.missing, turns, first, p.steps)
    if p.guess:
        far = tree.far_from_future(tr, have, t[:t.index("_") + 1])
        k.turns = None if far else turns
        k.vague = "未来时代才有，先把前面的研究完" if far or not turns else f"约 {turns} 回合，前置每局不一样，只能估"
    return k


LONG = 12  # 要研究这么多回合以上的，等的时候先做别的


def distance_text(sit: Situation, t: str) -> str:
    k = distance(sit, t)
    return _how_far(k) if k else ""


def _how_far(k: KeyState) -> str:
    if k.vague:
        return k.vague
    when = f"，约 {k.turns} 回合" if k.turns else ""
    return f"现在就能研究{when}" if k.steps == 1 else f"还差 {k.steps} 项{when}"


def next_keys(sit: Situation, kind: str, each: int = 2) -> list[KeyState]:
    """接下来的几个关键科技和市政，科技在前。"""
    out = []
    for pre in (T, C):
        n = 0
        for t, use in ROUTES[kind].keys:
            if not t.startswith(pre) or n >= each:
                continue
            k = distance(sit, t)
            if k is not None:
                k.use = use
                out.append(k)
                n += 1
    return out


def road_bonus(sit: Situation, kind: str) -> dict[str, tuple[float, str]]:
    """在通往下一个关键节点的路上的科技和市政：{类型: (加分, 理由)}。research.py 用。"""
    out: dict[str, tuple[float, str]] = {}
    for pre in (T, C):
        for i, k in enumerate(k for k in next_keys(sit, kind) if k.type.startswith(pre)):
            for t in k.path:
                why = k.use if t == k.type else f"通往「{k.name}」（{k.use}）" + ("" if k.vague else f"，还差 {k.steps} 项")
                pts = (16, 7)[i] + (4 if t == k.type else 0)
                if out.get(t, (0, ""))[0] < pts:
                    out[t] = (pts, why)
    return out


# ------------------------------------------------------------------ 建议跟着路线走

PARTNER = {"科技": ("金币", "文化", "扩张", "人口"), "文化": ("科技", "奇观", "宗教"), "外交": ("金币", "科技", "文化"), "征服": ("科技", "金币"), "宗教": ("金币", "科技", "文化")}


def focus_for(kind: str, own: tuple[str, ...]) -> tuple[str, ...]:
    """选了路线以后的倾向：路线排第一，其次是和它搭得上的，文明自己擅长的跟在后面。"""
    mate = next((f for f in own if f in PARTNER[kind]), PARTNER[kind][0])
    return tuple(dict.fromkeys((kind, mate, *own)))


def eta_text(sit: Situation, v: View) -> str:
    """「照现在的速度，大约第 320 回合赢」。太早、算不出来时返回空。"""
    e = v.eta
    if e is None or pace.std_turn(sit) < 70:
        return ""
    limit = sit.race.last_turn if sit.race else 0
    if e.turn is None:
        return "照现在的速度赢不了，得先把下面慢的地方补上。" if v.index >= 2 else ""
    if e.turn <= sit.overview.turn + 1 and v.route.kind == "文化":
        return "已经够了，下一回合就该赢了。"
    if limit and e.turn > limit:
        return f"照现在的速度，到第 {limit} 回合（最后一回合）还赢不了，要加快。"
    left = e.turn - sit.overview.turn
    s = f"照现在的速度，大约第 {e.rounded if left > 25 else e.turn} 回合赢" + (f"，还有 {left} 回合左右" if left <= 60 else "")
    return s + (f"（最后一回合是第 {limit} 回合，来得及）。" if limit and v.index >= 2 else "。")


def brief_section(sit: Situation, kind: str = "") -> str:
    """给 AI 的路线段落。kind 留空就是玩家选的那条。"""
    kind = kind or sit.route or ""
    if not kind:
        return ""
    v = view(sit, kind)
    who = "玩家自己选的" if not sit.route_auto else "按文明推荐的，玩家没改"
    lines = [f"## 玩家这局的胜利路线：{kind}胜利（{who}）" if kind == sit.route else f"## 如果走{kind}胜利",
             f"- 怎么赢：{v.route.win}", f"- 现在：{v.step}「{v.stage.name}」。{v.stage.why}"]
    if t := eta_text(sit, v):
        lines.append(f"- {t}")
    for s in v.owed + v.goals:
        mark = "已做到" if s.done else "没读到" if s.done is None else "还没"
        lines.append(f"- [{mark}] {s.line}" + (f"（{s.extra}）" if s.extra else "") + (f"；还缺：{'、'.join(s.lack[:4])}" if s.lack else ""))
    from civ6_advisor.catchup import reasons

    for g in pace.gauges(sit):
        if g.slow:
            why = "；".join(reasons(sit, g.key))
            lines.append(f"- {g.name}偏慢：{g.now:.0f}（一般该有 {g.line:.0f}）" + (f"。能补的：{why}" if why else ""))
    return "\n".join(lines)

