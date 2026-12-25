"""一局像样的对局，在任意回合停下来：给「路线」、中后期建议和界面截图用。

产出按 pace.LINES 走（mult 调快慢），科技和市政按攒下的点数往路线上研究，城市按年龄长大、造区域和建筑。
生成的是查询的原始输出，再走一遍真的读取和解析。
"""

from __future__ import annotations

import asyncio
import math

from real_format import CHAIN, can_build, city, fake_game, lines, race_lines

from civ6_advisor import pace, route
from civ6_advisor.coach import Tracker
from civ6_advisor.game import Situation, collect_situation
from civ6_advisor.names import type_name
from civ6_advisor.tree import FALLBACK

NAMES = ["亚琛", "柏林", "科隆", "法兰克福", "美因茨", "汉堡", "慕尼黑", "不来梅", "莱比锡", "德累斯顿", "纽伦堡", "汉诺威", "斯图加特", "多特蒙德", "基尔", "波恩"]
D_TECH = {"CAMPUS": "TECH_WRITING", "COMMERCIAL_HUB": "TECH_CURRENCY", "INDUSTRIAL_ZONE": "TECH_APPRENTICESHIP", "HOLY_SITE": "TECH_ASTROLOGY",
          "ENCAMPMENT": "TECH_BRONZE_WORKING", "HARBOR": "TECH_CELESTIAL_NAVIGATION", "THEATER": "CIVIC_DRAMA_POETRY",
          "ENTERTAINMENT_COMPLEX": "CIVIC_GAMES_RECREATION", "SPACEPORT": "TECH_ROCKETRY"}
B_TECH = {"LIBRARY": "TECH_WRITING", "UNIVERSITY": "TECH_EDUCATION", "RESEARCH_LAB": "TECH_CHEMISTRY", "MARKET": "TECH_CURRENCY", "BANK": "TECH_BANKING",
          "STOCK_EXCHANGE": "TECH_ECONOMICS", "WORKSHOP": "TECH_APPRENTICESHIP", "FACTORY": "TECH_INDUSTRIALIZATION", "COAL_POWER_PLANT": "TECH_INDUSTRIALIZATION",
          "AMPHITHEATER": "CIVIC_DRAMA_POETRY", "MUSEUM_ART": "CIVIC_HUMANISM", "BROADCAST_CENTER": "TECH_RADIO", "LIGHTHOUSE": "TECH_CELESTIAL_NAVIGATION",
          "SHRINE": "TECH_ASTROLOGY", "TEMPLE": "CIVIC_THEOLOGY", "ARENA": "CIVIC_GAMES_RECREATION", "BARRACKS": "TECH_BRONZE_WORKING"}
ORDER = {"科技": ["CAMPUS", "COMMERCIAL_HUB", "INDUSTRIAL_ZONE", "THEATER"], "文化": ["THEATER", "CAMPUS", "COMMERCIAL_HUB", "INDUSTRIAL_ZONE"],
         "外交": ["COMMERCIAL_HUB", "CAMPUS", "INDUSTRIAL_ZONE", "THEATER"], "征服": ["ENCAMPMENT", "CAMPUS", "COMMERCIAL_HUB", "INDUSTRIAL_ZONE"],
         "宗教": ["HOLY_SITE", "CAMPUS", "COMMERCIAL_HUB", "THEATER"]}
ERA = ((1, "远古时代"), (45, "古典时代"), (85, "中世纪"), (130, "文艺复兴时期"), (170, "工业时代"), (210, "现代"), (245, "原子能时代"), (280, "信息时代"), (320, "未来时代"))


def studied(pre: str, points: float, kind: str) -> tuple[set[str], dict[str, float]]:
    """攒了这么多点，研究出了哪些；没研究完的投了多少。路线上的优先，顺手也点便宜的。"""
    have: set[str] = set()
    nodes = {t: n for t, n in FALLBACK.nodes.items() if t.startswith(pre)}
    road: list[str] = []
    for t, _ in route.ROUTES[kind].keys:
        if t.startswith(pre) and t in nodes:
            road += [s for s in FALLBACK.path(t, set()).steps if s not in road]
    while True:
        ready = [t for t, n in nodes.items() if t not in have and all(p in have for p in n.needs) and n.era != "ERA_FUTURE"]
        if not ready:
            return have, {}
        t = min(ready, key=lambda t: (nodes[t].left * (1 if t in road else 1.8), t))
        if points < nodes[t].left:
            return have, {t: points}
        points -= nodes[t].left
        have.add(t)


def raw(turn: int, kind: str = "科技", mult: float = 1.0, civ: str = "CIVILIZATION_GERMANY", idle: int = 2, launched: int | None = None, flown: int = 0,
        speed: int = 100, cities: int | None = None, faith: int | None = None, visitors: int | None = None) -> dict:
    k = speed / 100
    std = turn / k
    sci, cul = pace.line("sci", std) * mult, pace.line("cul", std) * mult
    techs, doing = studied("TECH_", sum(pace.line("sci", t / k) * mult for t in range(1, turn)) / k, kind)
    civics, pushing = studied("CIVIC_", sum(pace.line("cul", t / k) * mult for t in range(1, turn)) / k, kind)
    known = techs | civics
    n = cities if cities is not None else max(1, round(pace.line("cities", std) * mult))
    d = lines()
    era = next(name for t, name in reversed(ERA) if std >= t)
    gold = 40 + turn * 1.5
    d["overview"] = [f"{turn}|0|德国|腓特烈一世|{gold}|{4 + std * .3:.1f}|{sci:.1f}|{cul:.1f}|{faith if faith is not None else round(std * 2)}.0|"
                     f"{next(iter(doing), 'None')}|{next(iter(pushing), 'None')}|{n}|{n + 4}|{round(20 + std * 2.2)}|{round(std)}|{1 + round(std / 60)}|{n * 6}|30.0|12.0",
                     "RANK|1|蒙古|100", f"EXPLORE|{min(1100, 100 + turn * 5)}|1200", "RELSLOTS|3|4", f"ERA|{era}|10|12|24", "MAXTURNS|500", "DIFFICULTY|王子",
                     "UNITBREAKDOWN|弓箭手:1|3", f"SPEED|GAMESPEED_X|{'标准' if speed == 100 else '快速'}|{speed}"]
    d["identity"] = [f"ID|{civ}|LEADER_BARBAROSSA|德国|腓特烈一世"]
    d["cities"], d["production"] = [], {}
    order = ORDER[kind]
    names, blds_all = [], 0
    for i in range(n):
        born = 1 if i == 0 else round(18 + i * 15)
        age = max(4, std - born)
        pop = max(2, min(20, round(2 + age / 13 + (3 if i == 0 else 0))))
        slots = 1 + (pop - 1) // 3
        dist = [x for x in order if D_TECH[x] in known][:min(slots, 1 + int(age // 30))]
        if i == 0 and "TECH_ROCKETRY" in techs and launched is not None:
            dist = ["SPACEPORT", *dist]
        blds = ["MONUMENT", "GRANARY"] if age > 15 else []
        if i == 0:
            blds.append("PALACE")
        for x in dist:
            for lvl, (b, _) in enumerate(CHAIN.get(x, [])):
                if B_TECH.get(b, "") in known and age > 25 + lvl * 35:
                    blds.append(b)
        blds_all += len(blds)
        prod = round((5 + pop * 1.4 + (12 if "FACTORY" in blds else 5 if "WORKSHOP" in blds else 0)) * (1.6 if i == 0 else 1) * (1 + std / 400), 1)
        busy = i >= idle
        cid = 65536 * (i + 1) + i
        names.append(NAMES[i])
        d["cities"].append(city(id=cid, name=NAMES[i], xy=f"{12 + (i % 4) * 6},{12 + (i // 4) * 6}", pop=pop, prod=prod, housing=pop + 2.0, am=math.ceil(pop / 2) + 1,
                                grow=8, item="BUILDING_WALLS" if busy else "nothing", left=5 if busy else 0,
                                dist=";".join(f"DISTRICT_{x}@{13 + (i % 4) * 6 + j % 2},{12 + (i // 4) * 6 + j // 2 + 1}" for j, x in enumerate(dist))))
        d["cities"].append(f"CITYBLDG|{cid}|{','.join(blds)}")
        opts = can_build(prod, [x for x in dist if x in CHAIN], blds, (), [("SETTLER", 80 + 30 * n), ("BUILDER", 50 + 4 * n), ("TRADER", 60), ("ARCHER", 60), ("CATAPULT", 120)], False)
        opts = [o for o in opts if not o.startswith("BUILDING|") or o.split("|")[1].removeprefix("BUILDING_") not in B_TECH
                or B_TECH[o.split("|")[1].removeprefix("BUILDING_")] in known]
        at = opts.index("PROJECTS:")
        cost = 54 * (1 + len(known) / 12)
        opts[at:at] = [f"DISTRICT|DISTRICT_{x}|{cost:.0f}|{max(1, round(cost / prod))}|-1" for x in D_TECH if x not in dist and D_TECH[x] in known and slots > len(dist) and x != "SPACEPORT"]
        if "TECH_ROCKETRY" in techs and "SPACEPORT" not in dist:
            opts.insert(at, f"DISTRICT|DISTRICT_SPACEPORT|1800|{round(1800 / prod)}|-1")
        if "SPACEPORT" in dist and launched is not None and launched < 4:
            p = ["EARTH_SATELLITE", "MOON_LANDING", "MARS_BASE", "EXOPLANET_EXPEDITION"][launched]
            t = ["ROCKETRY", "SATELLITES", "NANOTECHNOLOGY", "SMART_MATERIALS"][launched]
            if "TECH_" + t in techs:
                opts.insert(-1, f"PROJECT|PROJECT_LAUNCH_{p}|{900 + 400 * launched}|{round((900 + 400 * launched) / prod)}|-1")
        d["production"][cid] = opts
    d["facts"] = [*(f"TECH|{t}" for t in techs), *(f"CIVIC|{t}" for t in civics), f"MIL|{round(80 + std * 3)}", "TERR|RIVER|9", "TERR|HILLS|12"]
    d["precise"] = ["PANCOST|25"]
    d["units"] = ["1|1|弓箭手|UNIT_ARCHER|13,12|2/2|100/100|15|25|0||0|0||0||", "2|2|勇士|UNIT_WARRIOR|18,12|2/2|100/100|20|0|0||0|0||0||",
                  *(f"{30 + i}|{30 + i}|弓箭手|UNIT_ARCHER|{12 + i},13|2/2|100/100|15|25|0||0|0||0||" for i in range(n - 1)),
                  *(f"{10 + i}|{10 + i}|商人|UNIT_TRADER|12,12|2/2|100/100|0|0|0||0|0||0||" for i in range(max(1, sum("MARKET" in x for x in d["cities"]))) if "CIVIC_FOREIGN_TRADE" in civics)]
    d["threats"], d["notifications"], d["settle"] = ["NO_THREATS"], ["TOTAL|0|0"], []

    def opt(t: str) -> str:
        node = FALLBACK.nodes[t]
        left = max(1, math.ceil(node.left / (sci if t.startswith("TECH") else cul)))
        kind_ = "TECH" if t.startswith("TECH") else "CIVIC"
        return f"{kind_}|{type_name(t)}|{t}|{node.cost}|{20 if t in doing or t in pushing else 0}|{left}|UNBOOSTED|条件|{'东西|' if kind_ == 'TECH' else ''}{','.join(node.needs)}|{node.era}"

    ready = [t for t, x in FALLBACK.nodes.items() if t not in known and x.era != "ERA_FUTURE" and all(p in known for p in x.needs)]
    cur_t, cur_c = next(iter(doing), None), next(iter(pushing), None)
    d["overview"][0] = d["overview"][0].replace(f"|{cur_t}|", f"|{type_name(cur_t) if cur_t else 'None'}|").replace(f"|{cur_c}|", f"|{type_name(cur_c) if cur_c else 'None'}|")
    d["tech"] = [f"CURRENT|{type_name(cur_t) if cur_t else 'None'}|4|{type_name(cur_c) if cur_c else 'None'}|5", f"COMPLETED|{len(techs)}|{len(civics)}", *(opt(t) for t in ready)]
    d["tree"] = [f"NODE|{x.type}|{round(x.cost * k)}|{round(({**doing, **pushing}).get(x.type, 0))}|0|{x.era}|{','.join(x.needs)}" for x in FALLBACK.nodes.values()]
    done = launched or 0
    d["race"] = race_lines(done, 12, ("1|3|0|1", "2|5|1|0", "3|2|0|0"), ("1|34|14|哈拉和林", "2|60|20|雅典"), round(500 * k) + 1)
    d["diplomacy"] = [x for i, c in enumerate(("蒙古", "希腊", "罗马"), 1) for x in
                      (f"CIV|{i}|{c}|某人|1|0|{'FRIENDLY' if i == 2 else 'NEUTRAL'}|5|1|0|0|0|0", f"MILITARY|{i}|{round(100 + std * 2.5 * i / 2)}|100", f"CIVCITIES|{i}|{2 + round(std / 40)}")]
    d["rivals"] = [f"RIVAL|{i}|{c}|{round(20 + std * (1.6 + i * .2))}|{2 + round(std / 45)}|18|{sci * (.6 + .15 * i):.1f}|{cul * (.6 + .2 * i):.1f}|10.0|{round(100 + std * 2)}|9|6|20.0|0|{round(std / 40)}|" for i, c in enumerate(("蒙古", "希腊", "罗马"), 1)]
    vis = visitors if visitors is not None else round(max(0, std - 130) * .25)
    stay = round(sum(pace.line("cul", t) for t in range(1, round(std))) / 100)
    d["extras"] = [f"TRADE|{1 + sum('MARKET' in x for x in d['cities'])}|{max(1, sum('MARKET' in x for x in d['cities']))}|{max(1, sum('MARKET' in x for x in d['cities']))}", "ERA|NORMAL|20|1|1", "VON|VICTORY_TECHNOLOGY,VICTORY_CULTURE,VICTORY_CONQUEST,VICTORY_RELIGIOUS,VICTORY_DIPLOMATIC",
                   f"VIC|0|德国|{flown}|50|{round(std / 50)}|{vis}|{stay}|{-1 if kind != '宗教' else 5}|-1",
                   f"VIC|1|蒙古|0|50|{round(std / 60)}|{round(vis * .5)}|{round(stay * .7)}|-1|{5 if kind == '宗教' and std > 120 else -1}", f"VIC|2|希腊|0|50|{round(std / 45)}|{round(vis * .8)}|{round(stay * 1.3)}|2|2",
                   f"VIC|3|罗马|0|50|{round(std / 70)}|{round(vis * .4)}|{stay}|-1|-1", f"VME|0|1|4|{2 if kind == '宗教' and std > 120 else 1}"]
    if kind == "宗教" and std > 60:
        d["overview"].append("REL|0|德国|新教")
    tier = 3 if civics & {"CIVIC_SUFFRAGE", "CIVIC_CLASS_STRUGGLE", "CIVIC_TOTALITARIANISM"} else 2 if "CIVIC_EXPLORATION" in civics else 1 if "CIVIC_POLITICAL_PHILOSOPHY" in civics else 0
    gov = ("GOVERNMENT_CHIEFDOM|酋邦", "GOVERNMENT_CLASSICAL_REPUBLIC|古典共和", "GOVERNMENT_MERCHANT_REPUBLIC|商人共和国", "GOVERNMENT_COMMUNISM|共产主义")[tier]
    d["policies"] = [f"GOV|{gov}|2", "SLOT|0|SLOT_ECONOMIC|POLICY_URBAN_PLANNING|城市规划", "AVAIL|POLICY_URBAN_PLANNING|城市规划|+1|SLOT_ECONOMIC"]
    d["pantheon"] = ["STATUS|1|BELIEF_DIVINE_SPARK|神圣火花|10.0" if std > 30 else "STATUS|0|None|None|10.0"]
    d["city_states"] = ["TOKENS|0", "CS|12|日内瓦|Scientific|3|0|德国|1", "CS|13|布鲁塞尔|Industrial|1|-1|None|1"]
    return d


def game_at(turn: int, kind: str = "科技", mult: float = 1.0, **kw) -> Situation:
    """读出第 turn 回合的局势，带上之前每回合的产出记录。"""
    sit = asyncio.run(collect_situation(fake_game(raw(turn, kind, mult, **kw))))
    t = Tracker()
    t.set_route(kind)
    k = kw.get("speed", 100) / 100
    last = pace.snap(sit)
    t.data["log"] = [list(last._replace(turn=i, sci=round(pace.line("sci", i / k) * mult, 1), cul=round(pace.line("cul", i / k) * mult, 1),
                                        cities=max(1, round(pace.line("cities", i / k) * mult)), visitors=max(0, last.visitors - (turn - i) // 2),
                                        need=max(1, last.need - (turn - i) // 4), space=max(0, last.space - (turn - i)))) for i in range(1, turn)]
    t.data["last_turn"], t.data["civ"] = turn - 1, sit.civ.civ_type
    t.observe(sit)
    return sit
