"""玩法：中后期生产、换政体、战斗测算、平民危险、胜利进度。"""

import asyncio

from real_format import can_build, city, fake_game, lines

from civ6_advisor.game import collect_situation
from civ6_advisor.production import best_soldier, plan_idle, suggest_for_city
from civ6_advisor.rules import Priority, analyze
from civ6_advisor.rules.combat import damage, effective
from civ6_advisor.victory import rivals_close, routes

A, B, C = 65536, 131073, 196610


def world(**kw):
    d = lines()
    d["threats"] = ["NO_THREATS"]
    d["notifications"] = []
    d.update(kw)
    return asyncio.run(collect_situation(fake_game(d)))


def find(sit, part):
    return next((f for f in analyze(sit) if part in f.title), None)


def midgame(**kw):
    d = lines()
    ov = d["overview"]
    ov[0] = ov[0].replace("60|0|", "150|0|", 1)
    base = dict(
        overview=ov,
        cities=[city(prod=45.0, dist="DISTRICT_CAMPUS@21,14;DISTRICT_INDUSTRIAL_ZONE@20,15"), f"CITYBLDG|{A}|PALACE,MONUMENT,GRANARY,LIBRARY,WORKSHOP",
                city(id=B, name="荆州", xy="26,14", prod=22.0, dist="DISTRICT_CAMPUS@27,14"), f"CITYBLDG|{B}|MONUMENT,GRANARY",
                city(id=C, name="洛阳", xy="32,14", prod=20.0, dist="DISTRICT_THEATER@33,14"), f"CITYBLDG|{C}|MONUMENT,GRANARY"],
        precise=[f"AMEN|{c}|4|3" for c in (A, B, C)],
        units=[f"{i}|{i}|火枪手|UNIT_MUSKETMAN|20,14|2/2|100/100|55|0|0||0|0||0||" for i in range(1, 4)],
        facts=["CIVIC|CIVIC_FOREIGN_TRADE", "MIL|300"],
        extras=["TRADE|3|2|2", "ERA|NORMAL|20|1|1"],
        production={A: can_build(45, ["CAMPUS", "INDUSTRIAL_ZONE"], ["MONUMENT", "GRANARY", "LIBRARY", "WORKSHOP"], [("RUHR_VALLEY", 600)], [("TRADER", 200)]),
                    B: can_build(22, ["CAMPUS"], ["MONUMENT", "GRANARY"], [("RUHR_VALLEY", 400)], [("TRADER", 100)]),
                    C: can_build(20, ["THEATER"], ["MONUMENT", "GRANARY"], (), [("TRADER", 100)])},
    )
    base.update(kw)
    return world(**base)


# ---------------- 生产


def test_midgame_cities_build_district_buildings():
    sit = midgame()
    plan = {c.name: plan_idle(sit)[c.city_id][1][0].item for c in sit.cities}
    assert plan["长沙"] in ("BUILDING_UNIVERSITY", "BUILDING_FACTORY")
    assert plan["荆州"] == "BUILDING_LIBRARY"
    assert plan["洛阳"] in ("BUILDING_AMPHITHEATER", "DISTRICT_CAMPUS")


def test_idle_cities_do_not_all_build_traders():
    lst = can_build(20, [], ["MONUMENT", "GRANARY", "WALLS", "SEWER"], (), [("TRADER", 60)], more_districts=False)
    ov = lines()["overview"]
    sit = midgame(production={A: lst, B: lst, C: lst}, overview=[ov[0].replace("60|0|", "150|0|", 1).replace("|300.0|", "|10.0|", 1), *ov[1:]])
    tops = [p[0].item for _, p in plan_idle(sit).values() if p]
    assert tops.count("UNIT_TRADER") == 1  # 商路只空 1 条


def test_wonder_only_in_the_strongest_city():
    sit = midgame()
    has = {c.name: any(p.item == "BUILDING_RUHR_VALLEY" for p in suggest_for_city(sit, c)) for c in sit.cities}
    assert has["长沙"] and not has["荆州"]


def test_small_army_is_noticed():
    sit = midgame(units=["1|1|弓箭手|UNIT_ARCHER|20,14|2/2|100/100|15|25|0||0|0||0||"],
                  cities=[city(id=65536 * (i + 1), name=f"城{i}", xy=f"{20 + 6 * i},14") for i in range(5)],
                  production={65536 * (i + 1): can_build(20, units=[("WARRIOR", 40), ("KNIGHT", 180), ("CATAPULT", 120)]) for i in range(5)})
    p = next(p for p in suggest_for_city(sit, sit.cities[0]) if p.item.startswith("UNIT_"))
    assert p.item == "UNIT_KNIGHT" and "兵太少" in p.reasons[0]


def test_best_soldier_is_current_and_not_siege():
    from civ_mcp.lua import ProductionOption as O

    av = {o.item_name: o for o in (O("UNIT", "UNIT_WARRIOR", 40, 2), O("UNIT", "UNIT_CATAPULT", 120, 5), O("UNIT", "UNIT_ROMAN_LEGION", 110, 5),
                                   O("UNIT", "UNIT_KNIGHT", 180, 30), O("UNIT", "UNIT_MISSIONARY", 200, 5))}
    assert best_soldier(av) == "UNIT_ROMAN_LEGION"  # 特色单位也认；骑士要造太久


def test_opening_starts_with_a_scout():
    d = lines()
    d["overview"][0] = d["overview"][0].replace("60|0|", "2|0|", 1)
    sit = world(overview=d["overview"], cities=[city(pop=1, prod=5.0), f"CITYBLDG|{A}|PALACE"],
                units=["5|5|勇士|UNIT_WARRIOR|21,14|2/2|100/100|20|0|0||0|0||0||"],
                production=can_build(5, units=[("SCOUT", 30), ("WARRIOR", 40), ("SLINGER", 35), ("BUILDER", 50), ("SETTLER", 80)], more_districts=False))
    assert plan_idle(sit)[A][1][0].item == "UNIT_SCOUT"


def test_weak_city_buys_its_library():
    sit = midgame(production={B: can_build(8, ["CAMPUS"], ["MONUMENT", "GRANARY", "WALLS", "SEWER"], more_districts=False)},
                  cities=[city(prod=45.0, item="UNIT_ARCHER", left=3), f"CITYBLDG|{A}|PALACE",
                          city(id=B, name="荆州", xy="26,14", prod=8.0, dist="DISTRICT_CAMPUS@27,14"), f"CITYBLDG|{B}|MONUMENT,GRANARY"],
                  overview=[lines()["overview"][0].replace("60|0|", "150|0|", 1).replace("|300.0|", "|900.0|", 1), *lines()["overview"][1:]])
    f = find(sit, "荆州 没有在生产任何东西")
    assert f and "金买图书馆" in f.action
    assert find(sit, "金币：") is None  # 同一件事只说一遍


# ---------------- 政体


def test_government_upgrade():
    civics = ["CIVIC|CIVIC_POLITICAL_PHILOSOPHY", "CIVIC|CIVIC_EXPLORATION"]
    pol = ["GOV|GOVERNMENT_OLIGARCHY|寡头|1", "SLOT|0|SLOT_ECONOMIC|NONE|Empty"]
    f = find(midgame(facts=civics, policies=pol), "可以换成二级政体")
    assert f and "商人共和国" in f.title
    assert not find(midgame(facts=civics[:1], policies=pol), "可以换成")  # 同级不折腾


def test_government_for_war():
    civics = ["CIVIC|CIVIC_POLITICAL_PHILOSOPHY"]
    calm = find(midgame(facts=civics), "可以换成一级政体")
    war = find(midgame(facts=civics, diplomacy=["CIV|1|蒙古|成吉思汗|1|1|WAR|25|1|0|0|0|0"]), "可以换成一级政体")
    assert "古典共和" in calm.title and "寡头" in war.title


# ---------------- 战斗


def test_damage_formula():
    assert damage(30, 30) == 30
    assert 59 < damage(47, 30) < 60  # 高 17 点约两倍
    assert damage(90, 20) == 100
    assert effective(40, 50) == 35


def fight(units, threats):
    return world(units=units, threats=threats)


FOE = "THREAT|63|Barbarian|UNIT_BARBARIAN_WARRIOR|23,14|{hp}/100|CS:20|RS:0|dist:1|cs:1|uid:9"


def test_kill_plan_shoots_before_melee():
    t = "UNIT_BARBARIAN_WARRIOR@23,14({hp}hp)"
    units = [f"1|1|勇士|UNIT_WARRIOR|22,14|2/2|100/100|20|0|0|{t.format(hp=55)}|0|0||0||",
             f"2|2|弓箭手|UNIT_ARCHER|21,14|2/2|100/100|15|25|0|{t.format(hp=55)}|0|0||0||"]
    f = find(fight(units, [FOE.format(hp=55)]), "这回合能打掉蛮族勇士")
    assert f and f.action.startswith("先用弓箭手射") and "再勇士打" in f.action


def test_no_suicide_attacks():
    units = ["1|1|勇士|UNIT_WARRIOR|22,14|2/2|40/100|20|0|0|UNIT_KNIGHT@23,14(100hp)|0|0||0||"]
    sit = fight(units, ["THREAT|63|Barbarian|UNIT_KNIGHT|23,14|100/100|CS:48|RS:0|dist:1|cs:1|uid:9"])
    assert not find(sit, "能打掉") and not find(sit, "白打")


def test_archer_pokes_when_no_kill():
    units = ["2|2|弓箭手|UNIT_ARCHER|21,14|2/2|100/100|15|25|0|UNIT_BARBARIAN_WARRIOR@23,14(100hp)|0|0||0||"]
    f = find(fight(units, [FOE.format(hp=100)]), "远程单位可以白打")
    assert f and "弓箭手射蛮族勇士" in f.action


def test_units_without_moves_do_not_attack():
    units = ["2|2|弓箭手|UNIT_ARCHER|21,14|0/2|100/100|15|25|0|UNIT_BARBARIAN_WARRIOR@23,14(10hp)|0|0||0||"]
    assert not find(fight(units, [FOE.format(hp=10)]), "能打掉")


def test_lone_settler_next_to_barbarians():
    s = "1|1|开拓者|UNIT_SETTLER|22,12|2/2|100/100|0|0|0||0|0||0||"
    f = find(fight([s], [FOE.format(hp=100)]), "会被抓走")
    assert f and f.priority == Priority.URGENT and "退回" in f.action
    guard = "2|2|勇士|UNIT_WARRIOR|22,12|2/2|100/100|20|0|0||0|0||0||"
    assert not find(fight([s, guard], [FOE.format(hp=100)]), "会被抓走")  # 有兵护送


# ---------------- 胜利


VIC = ["VON|VICTORY_TECHNOLOGY,VICTORY_CULTURE,VICTORY_CONQUEST,VICTORY_RELIGIOUS",
       "VIC|0|中国|0|50|4|30|60|-1|-1", "VIC|1|蒙古|40|50|2|55|40|2|2", "VIC|2||0|50|0|3|70|-1|2", "VME|0|1|3|0"]


def test_routes_and_rivals():
    sit = midgame(extras=["TRADE|3|2|2", "ERA|NORMAL|20|1|1", *VIC])
    rs = {r.kind: r for r in routes(sit)}
    assert rs["文化"].state == "来访游客 30/71" and round(rs["文化"].pct) == 42
    assert "外交" not in rs and "宗教" not in rs  # 没开启 / 没创教
    kinds = {k for _, k, _, _ in rivals_close(sit)}
    assert kinds == {"科技", "文化", "宗教"}
    f = find(sit, "蒙古的科技胜利")
    assert f and f.priority == Priority.HIGH
    sit.route = "科技"
    x = next(r for r in sit.extras.victory if r.id == 0)
    x.visitors = 60
    assert "85%" in find(sit, "离文化胜利更近").title  # 选的是科技，文化反而快赢了


def test_unmet_civs_are_not_named():
    sit = midgame(extras=[*VIC[:-2], "VIC|2||49|50|0|3|70|-1|2", VIC[-1]])
    assert all(n for n, *_ in rivals_close(sit))


def test_settle_spot_warns_about_loyalty():
    sp = ["SETTLE|30,14|90.0|14|9|fresh|1|L:SILK|-9.0", "SETTLE|24,20|80.0|12|8|coast|1||0.0"]
    sit = world(units=["1|1|开拓者|UNIT_SETTLER|20,14|2/2|100/100|0|0|0||0|0||0||"], settle=sp)
    f = find(sit, "开拓者待落城")
    assert f.plots[1].x == 24 and "容易叛变" in f.action  # 守不住的排后面
