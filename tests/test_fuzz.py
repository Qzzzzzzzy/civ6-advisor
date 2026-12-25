"""随机局势压力测试：任何组合都不能报错，也不能把程序内部的东西漏给玩家看。"""

import asyncio
import random
import re

import pytest
from real_format import city, fake_game, lines

from civ6_advisor import coach, report, teach
from civ6_advisor.civs import CIVS
from civ6_advisor.game import collect_situation
from civ6_advisor.playstyles import PLAYSTYLES
from civ6_advisor.precise import is_builder
from civ6_advisor.production import _has_district, _threatened, suggest_for_city
from civ6_advisor.research import TAGS, tracks
from civ6_advisor.rules import analyze

UNITS = ["UNIT_SETTLER", "UNIT_BUILDER", "UNIT_WARRIOR", "UNIT_ARCHER", "UNIT_SCOUT", "UNIT_TRADER", "UNIT_KNIGHT",
         "UNIT_CATAPULT", "UNIT_MISSIONARY", "UNIT_GREAT_PROPHET", "UNIT_GALLEY", "UNIT_SPY", "UNIT_MUSKETMAN"]
DISTRICTS = ["CAMPUS", "HOLY_SITE", "THEATER", "COMMERCIAL_HUB", "HARBOR", "ENCAMPMENT", "INDUSTRIAL_ZONE", "SEOWON"]
POLICIES = ["GOD_KING:ECONOMIC", "URBAN_PLANNING:ECONOMIC", "DISCIPLINE:MILITARY", "ILKUM:ECONOMIC", "LIMITANEI:MILITARY",
            "RATIONALISM:ECONOMIC", "ISOLATIONISM:WILDCARD", "REVELATION:GREAT_PERSON", "CHARISMATIC_LEADER:DIPLOMATIC",
            "SERFDOM:ECONOMIC", "SOMETHING_NEW:MILITARY"]
RES = [("IVORY", "LUXURY", "CAMP"), ("IRON", "STRATEGIC", "MINE"), ("WHEAT", "BONUS", "FARM"), ("FISH", "BONUS", "FISHING_BOATS")]


def world(r: random.Random) -> dict:
    d = lines()
    turn = r.choice([1, 5, 20, 45, 80, 130, 200, 320])
    speed = r.choice([50, 67, 100, 150, 300])
    n = r.randint(0, 8)
    civ = r.choice(sorted(CIVS))
    d["identity"] = [f"ID|{civ}|LEADER_X|某国|某人"]
    d["overview"][0] = (f"{turn}|0|某国|某人|{r.randint(-50, 3000)}.0|{r.randint(-40, 200)}.0|{r.randint(0, 300)}.0|"
                        f"{r.choice([0, 3, 40, 200])}.0|{r.randint(0, 900)}.0|{r.choice(['None', '书写'])}|"
                        f"{r.choice(['None', '法典'])}|{n}|5|120|{r.randint(0, 300)}|3|{n * 4}|30.0|20.0")
    d["overview"][3] = f"RELSLOTS|{r.randint(0, 4)}|4"
    d["overview"] = [x for x in d["overview"] if not x.startswith(("ERA|", "SPEED|"))]
    if r.random() < .8:
        d["overview"].append(f"ERA|{r.choice(['远古时代', '中世纪', '工业时代'])}|{r.randint(0, 60)}|{r.randint(5, 30)}|{r.randint(31, 60)}")
    d["overview"].append(f"SPEED|GAMESPEED_X|某速度|{speed}")
    ids, spots = [], []
    d["cities"], d["facts"] = [], ["CIVIC|CIVIC_FOREIGN_TRADE", f"MIL|{r.randint(0, 900)}", "TERR|RIVER|9"]
    d["precise"] = [f"PANCOST|{25 * speed // 100}"]
    for i in range(n):
        x, y, cid = 10 + 5 * i, r.randint(8, 20), 65536 * (i + 1)
        ids.append(cid)
        spots.append((x, y))
        dist = ";".join(f"DISTRICT_{k}@{x + 1},{y + j}" for j, k in enumerate(r.sample(DISTRICTS, r.randint(0, 3))))
        item = r.choice(["nothing", "UNKNOWN", "UNIT_SETTLER", "UNIT_BUILDER", "DISTRICT_CAMPUS", "BUILDING_STONEHENGE", "PROJECT_X"])
        d["cities"].append(city(id=cid, name=f"城{i}", xy=f"{x},{y}", pop=r.randint(1, 18), prod=float(r.randint(0, 60)),
                                housing=float(r.randint(2, 18)), grow=r.choice([-1, 0, 4, 99]), item=item,
                                left=0 if item == "nothing" else r.choice([-1, 1, 9]), dist=dist,
                                loy=float(r.randint(-12, 8)), flip=r.choice([0, 5, 40]), gar=r.choice(["", "UNIT_ARCHER"])))
        blds = r.sample(["MONUMENT", "GRANARY", "LIBRARY", "SHRINE", "WALLS"], 2) + (["PALACE"] if i == 0 else [])
        d["cities"].append(f"CITYBLDG|{cid}|{','.join(blds)}")
        d["precise"].append(f"AMEN|{cid}|{r.randint(0, 8)}|{r.randint(0, 9)}")
        for res, cls, imp in r.sample(RES, 2):
            d["facts"].append(f"RES|城{i}|{x}|{y + 1}|RESOURCE_{res}|RESOURCECLASS_{cls}|IMPROVEMENT_{imp}|TECH_MINING|{r.randint(0, 1)}")
        d["facts"].append(f"CHOP|城{i}|{x - 1}|{y}|FEATURE_FOREST|20|{r.randint(0, 1)}")
    d["units"] = []
    for i in range(r.randint(0, 12)):
        u, uid = r.choice(UNITS), 1000 + i
        x, y = r.choice(spots or [(20, 14)])
        cs, rs = (20, 25) if u in ("UNIT_ARCHER", "UNIT_CATAPULT") else (0, 0) if u in UNITS[:2] + ["UNIT_TRADER"] else (30, 0)
        d["units"].append(f"{uid}|{i}|单位{i}|{u}|{x + r.randint(-3, 3)},{y}|2/2|{r.randint(1, 100)}/100|{cs}|{rs}|{r.randint(0, 3)}||0|{r.randint(0, 1)}|剑客|110||")
        if r.random() < .3:
            d["precise"].append(f"UPROMO|{uid}")
    d["threats"] = [
        f"THREAT|{r.choice([63, 1, 12, 62])}|对手|{r.choice(UNITS[2:4])}|{r.choice(spots or [(20, 14)])[0] + r.randint(-6, 6)},{r.randint(8, 20)}|50/100|CS:30|RS:0|dist:3|cs:{r.randint(0, 1)}|uid:{i}"
        for i in range(r.randint(0, 6))]
    ts, cs = [k for k in TAGS if k.startswith("TECH_")], [k for k in TAGS if k.startswith("CIVIC_")]
    d["tech"] = ["CURRENT|书写|3|法典|2", "COMPLETED|8|5",
                 "TECH|书写|TECH_WRITING|50|40|3|UNBOOSTED|遇见另一个文明|图书馆||ERA_ANCIENT",
                 *(f"TECH|科技{i}|{t}|{r.randint(20, 900)}|{r.randint(0, 99)}|{r.randint(-1, 40)}|{r.choice(['BOOSTED', 'UNBOOSTED'])}|条件|某物||E" for i, t in enumerate(r.sample(ts, 5))),
                 *(f"CIVIC|市政{i}|{t}|{r.randint(20, 900)}|{r.randint(0, 99)}|{r.randint(-1, 40)}|BOOSTED|条件||E" for i, t in enumerate(r.sample(cs, 4)))]
    d["diplomacy"] = [f"CIV|1|蒙古|成吉思汗|1|{r.randint(0, 1)}|{r.choice(['WAR', 'DENOUNCED', 'FRIENDLY', 'ALLIED', '9'])}|{r.randint(-10, 80)}|1|0|0|0|0",
                      f"MILITARY|1|{r.randint(0, 1500)}|{r.randint(0, 900)}"]
    d["rivals"] = [f"RIVAL|{i}|对手{i}|{r.randint(1, 900)}|{r.randint(0, 12)}|18|18.0|9.0|10.0|300|9|6|20.0|{r.randint(0, 50)}|{r.randint(0, 20)}|" for i in range(1, r.randint(1, 5))]
    d["policies"] = [f"GOV|{r.choice(['NONE', 'GOVERNMENT_OLIGARCHY'])}|某政体|3"]
    for i in range(r.randint(0, 5)):
        cur = r.choice(["NONE|Empty", "POLICY_GOD_KING|神王"])
        d["policies"].append(f"SLOT|{i}|SLOT_{r.choice(['ECONOMIC', 'MILITARY', 'DIPLOMATIC', 'WILDCARD'])}|{cur}")
    d["policies"] += [f"AVAIL|POLICY_{a}|卡{a and i}|效果|SLOT_{b}" for i, (a, b) in
                      enumerate(p.split(":") for p in r.sample(POLICIES, r.randint(0, 8)))]
    d["pantheon"] = [f"STATUS|{r.randint(0, 1)}|None|None|{r.randint(0, 200)}.0"] + [
        f"BELIEF|BELIEF_{b}|信条{i}|说明" for i, b in enumerate(["DIVINE_SPARK", "GOD_OF_THE_SEA", "UNKNOWN_NEW"][:r.randint(0, 3)])]
    d["city_states"] = [f"TOKENS|{r.randint(0, 4)}"] + [
        f"CS|{12 + i}|城邦{i}|{r.choice(['Scientific', 'Trade', 'LEADER_MINOR_CIV_NEW'])}|{r.randint(0, 7)}|{r.choice([-1, 0, 1, 63])}|某|{r.randint(0, 1)}" for i in range(r.randint(0, 4))]
    d["extras"] = [f"TRADE|{r.randint(0, 5)}|{r.randint(-1, 5)}|{r.randint(0, 5)}",
                   f"GP|GREAT_PERSON_CLASS_SCIENTIST|某人|{r.choice([0, 60])}|{r.randint(0, 90)}|{r.choice(['0.0', '3.0'])}|{r.choice(['true', 'false'])}|X",
                   f"STRAT|RESOURCE_IRON|{r.randint(0, 50)}|50|{r.randint(0, 4)}|{r.randint(0, 6)}", f"LUX|RESOURCE_SILK|{r.randint(1, 5)}",
                   f"ERA|{r.choice(['NORMAL', 'DARK', 'GOLDEN', 'HEROIC'])}|{r.randint(0, 40)}|1|{r.randint(0, 2)}",
                   f"DIST|DISTRICT_CAMPUS|1|{r.randint(0, 4)}|{r.randint(0, 4)}|40", "DIST|DISTRICT_THEATER|1|0|0|40"]
    return d


LEAK = re.compile(r"(UNIT|DISTRICT|BUILDING|POLICY|TECH|CIVIC|BELIEF|GOVERNOR|RESOURCE|IMPROVEMENT|NOTIFICATION|SLOT|FEATURE|LEADER)_[A-Z]"
                  r"|\bNone\b|\bnan\b|\binf\b|get_\w+\(|：。|。。|；。|、。|（）|「」|-\d+ ?回合|\{|\}")


@pytest.mark.parametrize("seed", range(400))
def test_random_world(seed):
    r = random.Random(seed)
    d = world(r)
    sit = asyncio.run(collect_situation(fake_game(d), lite=r.random() < .2))
    assert sit.errors == []
    if r.random() < .5 and sit.civ and sit.civ.civ_type in PLAYSTYLES:
        sit.playstyle = PLAYSTYLES[sit.civ.civ_type].id
    t = coach.Tracker(None)
    found = analyze(sit) + t.observe(sit)
    t.review(sit)
    for lesson in teach.LESSONS:
        lesson.when(sit, found)
    tracks(sit)
    report.full_brief(sit, found)
    for f in found:
        text = f"{f.title}\n{f.detail}\n{f.action}"
        assert not LEAK.search(text), f"{LEAK.search(text)[0]!r} in {text}"
        assert f.title and (f.detail or f.action)
    titles = [f.title for f in found]
    assert len(titles) == len(set(titles)), sorted(x for x in titles if titles.count(x) > 1)
    # 建议之间不能自相矛盾
    for c in sit.cities:
        opts = {o.item_name for o in sit.production_options.get(c.city_id, [])}
        picks = suggest_for_city(sit, c)
        if opts:
            assert {p.item for p in picks} <= opts  # 只推荐真能造的
        if picks and _threatened(sit, c):
            assert picks[0].item != "UNIT_SETTLER"
        for p in picks:
            if p.item.startswith("DISTRICT_"):
                assert not _has_district(c, p.item)
    if sum(1 for u in sit.units if is_builder(u)):
        assert not any("没有建造者" in x for x in titles)
