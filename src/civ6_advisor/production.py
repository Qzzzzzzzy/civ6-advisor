"""城市生产：识别首都、每座城在造什么，空闲时按局势和文明推荐造什么，并检查全国的生产缺口。

推荐候选（按局势打分）：开拓者、建造者、商人、军事单位、城墙、侦察兵、专业区、区域里的建筑、奇观、项目。
如果读到了该城的可生产列表，只推荐真正能造的项目，并使用游戏给的回合数。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from civ6_advisor.buildings import building_score, project_score, wonder_score
from civ6_advisor.civs import ResolvedProfile, profile_of
from civ6_advisor.game import Situation
from civ6_advisor.geo import hex_distance
from civ6_advisor.names import GAME, is_idle, production_cn
from civ6_advisor.precise import hostile_ids, is_builder
from civ6_advisor.rules.base import game_phase

# 军事单位按时代从强到弱的偏好（选能造的里面最靠前的）
MILITARY_PREF = (
    "UNIT_INFANTRY", "UNIT_LINE_INFANTRY", "UNIT_MUSKETMAN", "UNIT_PIKE_AND_SHOT", "UNIT_CROSSBOWMAN",
    "UNIT_MAN_AT_ARMS", "UNIT_PIKEMAN", "UNIT_SWORDSMAN", "UNIT_ARCHER", "UNIT_SPEARMAN", "UNIT_SLINGER",
    "UNIT_WARRIOR",
)
# 不算陆军主力的单位（其余 UNIT_ 都当军事单位，特色单位也包含在内）
NOT_ARMY = {
    "UNIT_" + k for k in (
        "SETTLER BUILDER TRADER SCOUT SKIRMISHER RANGER SPEC_OPS MISSIONARY APOSTLE INQUISITOR GURU WARRIOR_MONK SPY "
        "ARCHAEOLOGIST NATURALIST ROCK_BAND MILITARY_ENGINEER MEDIC SUPPLY_CONVOY BATTERING_RAM SIEGE_TOWER "
        "OBSERVATION_BALLOON DRONE CATAPULT TREBUCHET BOMBARD ARTILLERY ROCKET_ARTILLERY GALLEY QUADRIREME CARAVEL "
        "FRIGATE IRONCLAD PRIVATEER SUBMARINE DESTROYER BATTLESHIP MISSILE_CRUISER NUCLEAR_SUBMARINE AIRCRAFT_CARRIER "
        "BIPLANE FIGHTER BOMBER JET_FIGHTER JET_BOMBER ANTIAIR_GUN MOBILE_SAM NORWEGIAN_LONGSHIP BRAZILIAN_MINAS_GERAES "
        "ENGLISH_SEADOG BYZANTINE_DROMON PHOENICIA_BIREME GERMAN_UBOAT OTTOMAN_BARBARY_CORSAIR INDONESIAN_JONG "
        "PORTUGUESE_NAU DUTCH_ZEVEN_PROVINCIEN").split()
}


def is_army(unit_type: str) -> bool:
    return unit_type.upper().startswith("UNIT_") and unit_type.upper() not in NOT_ARMY


def army_size(sit: Situation) -> int:
    return sum(1 for u in sit.units if (u.combat_strength > 0 or u.ranged_strength > 0) and is_army(u.unit_type))


def best_soldier(avail: dict | None) -> str:
    """这座城现在能造的陆军里最当代的（造价最高），但别挑一个要造很久的。"""
    if avail is None:
        return "UNIT_WARRIOR"
    army = [o for k, o in avail.items() if is_army(k)]
    if not army:
        return next((u for u in MILITARY_PREF if u in avail), "UNIT_WARRIOR")
    quick = [o for o in army if 0 < o.turns <= 12] or [min(army, key=lambda o: o.turns if o.turns > 0 else 99)]
    return max(quick, key=lambda o: (o.cost, "ARCHER" in o.item_name or "CROSSBOW" in o.item_name)).item_name


FOCUS_DISTRICT = {
    "科技": "DISTRICT_CAMPUS", "文化": "DISTRICT_THEATER", "宗教": "DISTRICT_HOLY_SITE",
    "金币": "DISTRICT_COMMERCIAL_HUB", "外交": "DISTRICT_COMMERCIAL_HUB", "奇观": "DISTRICT_THEATER",
    "征服": "DISTRICT_ENCAMPMENT", "海洋": "DISTRICT_HARBOR", "扩张": "DISTRICT_COMMERCIAL_HUB",
    "人口": "DISTRICT_CAMPUS",
}
# 特色区域替代的通用区域
UNIQUE_DISTRICT_OF = {
    "DISTRICT_SEOWON": "DISTRICT_CAMPUS", "DISTRICT_OBSERVATORY": "DISTRICT_CAMPUS",
    "DISTRICT_ACROPOLIS": "DISTRICT_THEATER", "DISTRICT_LAVRA": "DISTRICT_HOLY_SITE",
    "DISTRICT_SUGUBA": "DISTRICT_COMMERCIAL_HUB", "DISTRICT_HANSA": "DISTRICT_INDUSTRIAL_ZONE",
    "DISTRICT_OPPIDUM": "DISTRICT_INDUSTRIAL_ZONE", "DISTRICT_IKANDA": "DISTRICT_ENCAMPMENT",
    "DISTRICT_THANH": "DISTRICT_ENCAMPMENT", "DISTRICT_ROYAL_NAVY_DOCKYARD": "DISTRICT_HARBOR",
    "DISTRICT_COTHON": "DISTRICT_HARBOR", "DISTRICT_STREET_CARNIVAL": "DISTRICT_ENTERTAINMENT_COMPLEX",
    "DISTRICT_HIPPODROME": "DISTRICT_ENTERTAINMENT_COMPLEX", "DISTRICT_MBANZA": "DISTRICT_NEIGHBORHOOD",
    "DISTRICT_BATH": "DISTRICT_AQUEDUCT", "DISTRICT_ORDU": "DISTRICT_ENCAMPMENT",
}


@dataclass
class Suggestion:
    item: str  # 类型名，如 UNIT_SETTLER
    name: str  # 中文名
    turns: int
    score: float
    reasons: list[str] = field(default_factory=list)


@dataclass
class CityProd:
    city: object  # CityInfo
    is_capital: bool
    building: str  # 中文名；空闲为 ""
    turns_left: int
    idle: bool
    picks: list[Suggestion] = field(default_factory=list)  # 只有空闲城市才有：生产力该造什么
    bought: object | None = None  # 建议直接用金币买的（buy_plan 的一项）


def is_capital(city) -> bool:
    return any(b.upper().removeprefix("BUILDING_") == "PALACE" for b in (city.buildings or []))


def _has_district(city, generic: str) -> bool:
    for d in city.districts or []:
        d = d.upper().split("@")[0]
        if not d.startswith("DISTRICT_"):
            d = "DISTRICT_" + d
        if d == generic or UNIQUE_DISTRICT_OF.get(d) == generic:
            return True
    return False


def _has_building(city, b: str) -> bool:
    return any(x.upper().removeprefix("BUILDING_") == b for x in (city.buildings or []))


def empire_status(sit: Situation) -> dict:
    """全国层面：已有/在造的开拓者、建造者，目标城市数。"""
    prof = profile_of(sit)
    queued = [c.currently_building or "" for c in sit.cities]
    return {
        "prof": prof,
        "settlers": sum(1 for u in sit.units if "SETTLER" in u.unit_type.upper()),
        "settlers_queued": sum(1 for q in queued if q.upper() == "UNIT_SETTLER"),
        "builders": sum(1 for u in sit.units if is_builder(u)),
        "builders_queued": sum(1 for q in queued if q.upper() == "UNIT_BUILDER"),
        "trader_slots": _trader_slots(sit),
        "army": army_size(sit) + sum(1 for q in queued if is_army(q)),
        "once": {q.upper() for q in queued if q.upper().startswith("BUILDING_") or q.upper() in ONCE},  # 全国只要一个的
        "target": _target(sit, prof),
        "phase": game_phase(sit),
    }


# 全国只能有一个的区域
ONCE = {"DISTRICT_GOVERNMENT", "DISTRICT_DIPLOMATIC_QUARTER"}


def _trader_slots(sit: Situation) -> int:
    """还能再养几个商人。没读到商路数据时：完全没有商人才算空 1 个。"""
    traders = sum(1 for u in sit.units if "TRADER" in u.unit_type.upper()) + \
        sum(1 for c in sit.cities if (c.currently_building or "").upper() == "UNIT_TRADER")
    if sit.extras is not None and sit.extras.trade_capacity is not None:
        traders = max(traders, sit.extras.traders)
        return max(0, sit.extras.trade_capacity - traders)
    return 1 if traders == 0 else 0


def _target(sit: Situation, prof) -> int:
    from civ6_advisor.playstyles import active

    ps = active(sit)
    if ps and ps.expand:
        return ps.expand
    return prof.expand if prof else 5


def _threatened(sit: Situation, city) -> bool:
    hostile = hostile_ids(sit)
    return any(t.owner_id in hostile and hex_distance(city.x, city.y, t.x, t.y) <= 4 for t in sit.threats)


def suggest_for_city(sit: Situation, city, st: dict | None = None) -> list[Suggestion]:
    st = st or empire_status(sit)
    prof: ResolvedProfile | None = st["prof"]
    phase = st["phase"]
    opts = sit.production_options.get(city.city_id) if sit.production_options else None
    avail = {o.item_name: o for o in opts} if opts else None
    cands: dict[str, Suggestion] = {}

    def add(item: str, score: float, why: str):
        if avail is not None and item not in avail:
            return
        if item == "UNIT_TRADER" and st["trader_slots"] <= 0:
            return  # 没有商路名额，造出来也只能闲着
        turns = avail[item].turns if avail is not None else 0
        s = cands.setdefault(item, Suggestion(item, production_cn(item), turns, 0.0))
        s.score += score
        s.reasons.append(why)

    capital = is_capital(city)
    n_cities = len(sit.cities)
    threatened = _threatened(sit, city)

    # 开拓者
    going = n_cities + st["settlers"] + st["settlers_queued"]
    if phase in ("开局", "前期") and going < st["target"] and city.population >= 2 and not threatened:
        who = f"{prof.name}前期目标约 {st['target']} 座城" if prof else f"前期目标约 {st['target']} 座城"
        add("UNIT_SETTLER", 50 + (10 if capital else 0), f"现有+在路上 {going} 座，{who}")
        from civ6_advisor.rules.rivals import city_benchmark

        bench = city_benchmark(sit)
        if going < bench:
            add("UNIT_SETTLER", 10, f"第 {sit.overview.turn} 回合一般该有约 {bench} 座城，落后了")
        t = avail["UNIT_SETTLER"].turns if avail is not None and "UNIT_SETTLER" in avail else 0
        if t and t <= 12:
            add("UNIT_SETTLER", 6, f"只要 {t} 回合（12 回合内能出就值得造）")
        elif t and t > 15:
            # 首都慢一点也认了；小城花十几回合造一个开拓者，不如先让自己长起来
            add("UNIT_SETTLER", -12 if capital else -32, f"要 {t} 回合太慢，最好用金币买，或者等人口多一点再造")
    # 建造者
    if sit.facts is not None:
        unimproved = len(sit.facts.improvable_now)  # 只算现在就能改良的（共同事实）
        blocked = len(sit.facts.blocked)
    else:
        unimproved = sum(len(c.unimproved_resources) for c in sit.cities)
        blocked = 0
    if st["builders"] + st["builders_queued"] == 0:
        if unimproved:
            add("UNIT_BUILDER", 45, f"全国没有建造者，有 {unimproved} 处资源现在就能改良")
        else:
            add("UNIT_BUILDER", 25, "全国没有建造者" + ("（资源还缺科技，先种田/砍树）" if blocked else ""))
        if prof and prof.leader and "建造者" in prof.leader.tip:
            add("UNIT_BUILDER", 10, f"{prof.leader.name}的建造者更强")
        if n_cities == 1 and city.population < 3 and sit.overview.turn <= 20:
            add("UNIT_BUILDER", -22, "首都人口还少，改良了也没人耕，先探路和防蛮族")
    # 防御
    want_army = max(2, round(n_cities * 0.8))
    if threatened or not city.garrison_unit and phase == "开局" and capital and n_cities == 1:
        early = sit.overview.turn <= 30 and not threatened and (avail is None or "UNIT_SLINGER" in avail)
        mil = "UNIT_SLINGER" if early else best_soldier(avail)
        add(mil, 75 if threatened else 20, "附近有敌军" if threatened else
            "首都还没有驻军，防蛮族" + ("；投石兵击杀单位还能触发弓术尤里卡" if mil == "UNIT_SLINGER" else ""))
    elif sit.overview.turn > 40 and st["army"] < want_army and avail is not None:
        gap = want_army - st["army"]
        add(best_soldier(avail), 20 + min(12, 4 * gap), f"全国只有 {st['army']} 个陆军，{n_cities} 座城至少要 {want_army} 个，兵太少容易被宣战")
    if sit.route == "征服" and avail is not None and not threatened and sit.overview.turn > 25:
        _war(sit, st, add, avail)
    if threatened and city.wall_max_hp == 0 and city.population >= 2:
        add("BUILDING_WALLS", 35, "附近有敌军，城里还没有城墙")
    # 侦察
    o = sit.overview
    scouts = sum(1 for u in sit.units if "SCOUT" in u.unit_type.upper())
    explored = o.explored_land / o.total_land if o.total_land else 1
    if o.turn <= 25 and scouts == 0 and capital and (explored < 0.15 or o.turn <= 8):
        add("UNIT_SCOUT", 46 if o.turn <= 8 and not threatened else 30, "还没有侦察兵，早探索能拿部落村庄、先遇见城邦（送使者）")
    # 纪念碑
    if not _has_building(city, "MONUMENT") and phase in ("开局", "前期"):
        low = o.culture_yield < 5 and o.turn < 45
        add("BUILDING_MONUMENT", 24 if low else 16,
            "还没有纪念碑" + (f"：文化只有 {o.culture_yield:.0f}/回合，前 35 回合最好有两座纪念碑（政策和政体靠它）" if low
                          else "，早期文化和忠诚的主要来源"))
    # 商人：有了对外贸易、商路有空位
    if (sit.facts is not None and "CIVIC_FOREIGN_TRADE" in sit.facts.civics and st["trader_slots"] > 0
            and o.turn > 20 and not threatened and city.population >= 3):
        add("UNIT_TRADER", (26 if capital else 20) if o.turn > 60 else (24 if capital else 14),
            f"商路还空着 {st['trader_slots']} 条：从新城去大城，新城多粮食和生产力；去别国多金币")
    # 粮仓
    if city.housing and city.population >= city.housing - 1 and not _has_building(city, "GRANARY"):
        add("BUILDING_GRANARY", 22, "住房快满了")
    # 专业区
    if city.population >= 3 and prof:
        for i, f in enumerate(prof.focus[:2]):
            d = FOCUS_DISTRICT.get(f)
            if not d or _has_district(city, d):
                continue
            # 特色区域：能造的列表里有它的替代版就用替代版
            unique = next((u for u, g in UNIQUE_DISTRICT_OF.items() if g == d and avail is not None and u in avail), None)
            if prof.religion == "必需" and d == "DISTRICT_HOLY_SITE" and o.our_religion:
                continue
            add(unique or d, (28, 20)[i], prof.why(f))
    if city.population >= 3 and not prof and not any(_has_district(city, d) for d in ("DISTRICT_CAMPUS", "DISTRICT_COMMERCIAL_HUB")):
        add("DISTRICT_CAMPUS", 20, "人口够了还没有专业区")
    # 宗教：需要宗教的文明，全国还没有圣地
    if prof and prof.religion == "必需" and not o.our_religion and not any(_has_district(c, "DISTRICT_HOLY_SITE") for c in sit.cities):
        unique = next((u for u, g in UNIQUE_DISTRICT_OF.items() if g == "DISTRICT_HOLY_SITE" and avail is not None and u in avail), None)
        add(unique or "DISTRICT_HOLY_SITE", 40, ("走宗教胜利要先有圣地" if prof.route == "宗教" else f"{prof.name}需要宗教") + "，全国还没有圣地")
    _develop(sit, city, st, add, avail, prof)
    # 正在打折的专业区：现在放下就锁定低价
    if sit.extras is not None:
        cheap = {d.type: d.discount for d in sit.extras.discounted()}
        for item in [i for i in cands if i.startswith("DISTRICT_")]:
            off = cheap.get(UNIQUE_DISTRICT_OF.get(item, item))
            if off:
                add(item, 5, f"正打折 -{off}%，放下就锁价")
    # 流派：路线上的生产项加分（威胁时不加，安全第一）
    _style_prod(sit, city, add, avail, threatened)
    # 马里/葡萄牙：建筑靠买，生产力用来出单位和区域
    if prof and prof.has("gold_buy"):
        for s in cands.values():
            if s.item.startswith("BUILDING_"):
                s.score -= 15
                s.reasons.append(f"{prof.name}手造建筑吃亏，最好用钱买")
    # 游戏自带顾问（生产列表里带推荐图标的那几项）：和我们想的一样就多一分把握；我们没主意时听它的
    hinted = sit.hints.builds.get(city.city_id, []) if sit.hints and not threatened else []
    nothing = not cands
    for item in hinted[:3]:
        if item in cands:
            cands[item].score += 4
            cands[item].reasons.append("游戏自带顾问也推荐")
        elif nothing:
            add(item, 8, "游戏自带顾问推荐")
    out = sorted(cands.values(), key=lambda s: (-s.score, s.turns or 99))
    for s in out:
        s.reasons = list(dict.fromkeys(s.reasons))
    return out


SIEGE = ("UNIT_BOMBER", "UNIT_ARTILLERY", "UNIT_BOMBARD", "UNIT_TREBUCHET", "UNIT_CATAPULT", "UNIT_SIEGE_TOWER", "UNIT_BATTERING_RAM")


def _war(sit: Situation, st: dict, add, avail: dict) -> None:
    """走征服路线：兵和攻城单位要一直跟得上。"""
    want = max(6, len(sit.cities) + 2)
    if st["army"] < want:
        add(best_soldier(avail), 26 + min(10, 2 * (want - st["army"])), f"走征服要主动出击，现在 {st['army']} 个陆军，凑到 {want} 个再开打")
    have = sum(1 for u in sit.units if u.unit_type.upper() in SIEGE) + sum(1 for c in sit.cities if (c.currently_building or "").upper() in SIEGE)
    best = next((s for s in SIEGE if s in avail), None)
    if best and have < 2 and st["army"] >= 3:
        add(best, 30 - 6 * have, "有城墙的城，没有攻城单位几乎打不动")


# 主打路线以外，也值得补的区域：(类型, 分, 理由)
OTHER_DISTRICTS = (
    ("DISTRICT_CAMPUS", 19, "不管走哪条路都要科技"),
    ("DISTRICT_COMMERCIAL_HUB", 18, "造好市场后多一条商路，外加金币"),
    ("DISTRICT_INDUSTRIAL_ZONE", 17, "生产力：之后造什么都更快"),
    ("DISTRICT_HARBOR", 16, "造好灯塔后多一条商路，沿海城还加住房"),
    ("DISTRICT_THEATER", 15, "文化：市政和政策卡推进更快"),
)


def _develop(sit: Situation, city, st: dict, add, avail, prof) -> None:
    """中后期的日常：区域里的建筑、补区域、奇观、项目。只在知道这座城能造什么时推荐。"""
    if avail is None:
        return
    o = sit.overview
    focus = tuple(prof.focus) if prof else ()
    amenity_bad = any(c.amenities < 0 for c in sit.cities)
    housing_full = bool(city.housing) and city.population >= city.housing - 1
    settling = len(sit.cities) + st["settlers"] + st["settlers_queued"] < st["target"]
    top_prod = max((c.production for c in sit.cities), default=0)

    def unique_or(d: str) -> str:
        return next((u for u, g in UNIQUE_DISTRICT_OF.items() if g == d and u in avail), d)

    for item, opt in avail.items():
        if opt.is_repair:
            add(item, 30, "被掠夺了，修好就能恢复产出")
        elif item.startswith("BUILDING_"):
            sc, why = building_score(item, opt.turns, focus, amenity_bad=amenity_bad, housing_full=housing_full,
                                     settling=settling, cities=len(sit.cities))
            if not sc and city.production >= top_prod * 0.8 and item not in st["once"]:
                sc, why = wonder_score(item, opt.turns, focus)
            if sc:
                add(item, sc, why)
        elif item.startswith("PROJECT_"):
            sc, why = project_score(item, focus)
            if sc:
                add(item, sc, why)
    main = {FOCUS_DISTRICT.get(f) for f in focus[:2]}
    for d, base, why in OTHER_DISTRICTS:
        if d in main or _has_district(city, d) or city.population < 4:
            continue
        # 商业中心和港口的商路名额每座城只算一次，已经有一个就不急着补另一个
        if d in ("DISTRICT_HARBOR", "DISTRICT_COMMERCIAL_HUB") and (
                _has_district(city, "DISTRICT_HARBOR") or _has_district(city, "DISTRICT_COMMERCIAL_HUB")):
            base -= 7
        u = unique_or(d)
        if u in avail:
            add(u, base - max(0, avail[u].turns - 10) * 0.6, why)
    if amenity_bad and city.population >= 4:
        add(unique_or("DISTRICT_ENTERTAINMENT_COMPLEX"), 21, "有城市宜居度为负，造好竞技场能补")
    if housing_full:
        add(unique_or("DISTRICT_AQUEDUCT"), 20, "住房满了，引水渠加住房")
        add(unique_or("DISTRICT_NEIGHBORHOOD"), 19, "住房满了，社区按魅力加住房")
    if "DISTRICT_GOVERNMENT" not in st["once"]:
        add("DISTRICT_GOVERNMENT", 27, "全国只能有一个：给 1 个总督头衔，旁边的区域都加相邻加成")
    if "DISTRICT_DIPLOMATIC_QUARTER" not in st["once"]:
        add("DISTRICT_DIPLOMATIC_QUARTER", 14 + (10 if "外交" in focus else 0), "全国只能有一个：更多使者和外交支持")
    if city.production >= top_prod * 0.8:
        add("DISTRICT_SPACEPORT", 34 + (12 if "科技" in focus else 0), "科技胜利必须要有，放在生产力最高的城，要平地")
    # 建造者不够用：能改良的格子比现有次数多
    if sit.facts is not None and o.turn > 40 and st["builders"] + st["builders_queued"] > 0:
        charges = sum(u.build_charges for u in sit.units if is_builder(u)) + 3 * st["builders_queued"]
        left = len(sit.facts.improvable_now) - charges
        if left >= 2:
            add("UNIT_BUILDER", 21, f"现有建造者的次数不够，还差 {left} 处资源没人改良")


def _has_cn(item: str) -> bool:
    n = production_cn(item)
    return item in GAME or bool(n) and not n.isascii()


def _style_prod(sit: Situation, city, add, avail, threatened: bool):
    from civ6_advisor.playstyles import active, progress

    ps = active(sit)
    if not ps or threatened:
        return
    for item, (pts, why) in ps.prod.items():
        if item.startswith("DISTRICT_"):
            if _has_district(city, item):
                continue
            unique = next((u for u, g in UNIQUE_DISTRICT_OF.items() if g == item and avail is not None and u in avail), None)
            add(unique or item, pts, f"「{ps.name}」：{why}")
        elif avail is not None or _has_cn(item):  # 读不到可造列表时，只推荐有中文名的通用项
            if item.startswith("BUILDING_") and _has_building(city, item.removeprefix("BUILDING_")):
                continue
            add(item, pts, f"「{ps.name}」：{why}")
    # 下一个里程碑是区域/单位时额外加分
    pr = progress(ps, sit)
    st = pr.next
    if st and st.cond[0] == "district" and not _has_district(city, st.cond[1]) and city.population >= 2:
        unique = next((u for u, g in UNIQUE_DISTRICT_OF.items() if g == st.cond[1] and avail is not None and u in avail), None)
        add(unique or st.cond[1], 25 if st in pr.late else 15, f"流派下一步：{st.text}")
    if st and st.cond[0] == "cities" and city.population >= 2:
        add("UNIT_SETTLER", 15, f"流派下一步：{st.text}")


def buy_instead(sit: Situation, city, picks: list[Suggestion]) -> tuple[object | None, list[Suggestion]]:
    """金币建议要在这座城买推荐的第一名时：返回 (购买项, 生产力该造的其余推荐)，免得又买又造。"""
    from civ6_advisor.rules.decisions import buy_plan

    b = next((b for b in buy_plan(sit) if b[2].city_id == city.city_id), None)
    if b and picks and picks[0].item == b[1].item_name:
        return b, [p for p in picks if p.item != b[1].item_name]
    return None, picks


def _note(st: dict, item: str) -> None:
    """一座城决定造它了：后面的城据此调整（商路名额、开拓者数量、只能有一个的奇观）。"""
    if item == "UNIT_SETTLER":
        st["settlers_queued"] += 1
    elif item == "UNIT_BUILDER":
        st["builders_queued"] += 1
    elif item == "UNIT_TRADER":
        st["trader_slots"] = max(0, st["trader_slots"] - 1)
    elif is_army(item):
        st["army"] += 1
    if item in ONCE or item.startswith("BUILDING_") and wonder_score(item, 1, ("科技", "文化", "金币", "宗教", "外交", "海洋", "奇观"))[0]:
        st["once"] = st["once"] | {item}


def plan_idle(sit: Situation) -> dict[int, tuple[object | None, list[Suggestion]]]:
    """给所有空闲城市分工：{城市 id: (建议用金币买的, 生产力该造的)}。

    一座一座地安排，前面的城定了，后面的就不再重复：不会五座城同时去造商人。
    """
    st = dict(empire_status(sit))
    out = {}
    idle = [c for c in sit.cities if is_idle(c.currently_building)]
    for c in sorted(idle, key=lambda c: (not _threatened(sit, c), -c.production)):
        bought, picks = buy_instead(sit, c, suggest_for_city(sit, c, st))
        if bought:
            _note(st, bought[1].item_name)
        if picks:
            _note(st, picks[0].item)
        out[c.city_id] = (bought, picks)
    return out


def city_overview(sit: Situation) -> list[CityProd]:
    """所有城市的生产状态，首都排第一。"""
    plan = plan_idle(sit)
    rows = []
    for c in sit.cities:
        idle = is_idle(c.currently_building)
        bought, picks = plan.get(c.city_id, (None, []))
        rows.append(CityProd(
            city=c, is_capital=is_capital(c), building=production_cn(c.currently_building),
            turns_left=c.production_turns_left, idle=idle,
            picks=picks, bought=bought,
        ))
    rows.sort(key=lambda r: (not r.is_capital, not r.idle))
    return rows


ADJ_CN = {"science": "科研", "culture": "文化", "faith": "信仰", "gold": "金币", "production": "生产力", "food": "食物"}


def _terrain(desc: str) -> str:
    """「平原 Hills 森林」→「平原丘陵，森林」。地形和地貌是游戏里的中文名，丘陵是上游加的英文标记。"""
    base, hills, rest = desc.strip().partition(" Hills")
    if hills and "丘陵" not in base:
        base += "丘陵"
    return "，".join(x for x in (*base.split(" "), *rest.split(" ")) if x)


def district_spot_text(sit: Situation, city, item: str) -> tuple[str, list]:
    """区域最佳地块的说明和要标的格子。"""
    from civ6_advisor.geo import Plot, describe

    spot = sit.district_spots.get(city.city_id) if sit.district_spots else None
    if not spot or spot[0] != item or not spot[1]:
        return "", []
    best = spot[1][0]
    adj = "、".join(f"{ADJ_CN.get(k, k)} +{v}" for k, v in best.adjacency.items() if v) or "无相邻加成"
    where = describe(sit.cities, best.x, best.y)
    text = f"最佳位置：{where}（{_terrain(best.terrain_desc)}，{adj}）"
    if len(spot[1]) > 1:
        alt = spot[1][1]
        text += f"；次选相邻 +{alt.total_adjacency}"
    plots = [Plot(p.x, p.y, "district", f"{production_cn(item)} +{p.total_adjacency}") for p in spot[1]]
    return text, plots


def suggestion_text(picks: list[Suggestion], n: int = 3) -> str:
    if not picks:
        return "挑一个符合当前路线的项目，别让生产力空转。"
    top = picks[0]
    s = f"推荐 {top.name}" + (f"（{top.turns} 回合）" if top.turns > 0 else "") + "：" + "；".join(top.reasons[:2])
    alts = "、".join(p.name for p in picks[1:n])
    return s + (f"。备选：{alts}" if alts else "")
