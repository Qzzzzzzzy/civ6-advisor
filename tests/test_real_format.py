"""真实游戏格式的全流程测试：原始文本 → 上游解析 → 校正 → 规则。"""

import asyncio

import pytest
from real_format import MARKS, city, fake_game, lines

from civ6_advisor import queries, report
from civ6_advisor.game import collect_situation
from civ6_advisor.production import _has_district, empire_status, suggest_for_city
from civ6_advisor.rules import analyze
from civ6_advisor.rules.decisions import buy_plan


def collect(data=None, broken=(), **kw):
    g = fake_game(data, broken)
    return asyncio.run(collect_situation(g, **kw)), g


def titles(sit):
    return [f.title for f in analyze(sit)]


def test_everything_reads_without_errors():
    sit, g = collect()
    assert sit.errors == []
    assert {k for k, _ in g._gs.conn.sent} >= {k for _, k in MARKS} - {"settle", "district", "sync"}
    assert [k for k, _ in g._gs.conn.sent].count("cities") == 1  # 没有上游的重复读取


def test_amenities_are_surplus_not_total():
    sit, _ = collect()
    assert [c.amenities for c in sit.cities] == [-3, 2]
    t = titles(sit)
    assert any("长沙 宜居度" in x for x in t) and not any("荆州 宜居度" in x for x in t)


def test_districts_with_coordinates_are_recognised():
    sit, _ = collect()
    c = sit.cities[0]
    assert _has_district(c, "DISTRICT_CAMPUS") and _has_district(c, "DISTRICT_HOLY_SITE")
    assert not any("@" in d for d in c.districts)
    assert not any(p.item == "DISTRICT_CAMPUS" for p in suggest_for_city(sit, c))


def test_resources_under_city_or_district_are_not_unimproved():
    sit, _ = collect()
    assert sit.cities[0].unimproved_resources == ["WHEAT@19,13"]


def test_pillaged_names_are_chinese():
    d = lines()
    d["cities"] = [city(), "CITYTILES|65536||MINE@19,14,FARM@19,13"]
    sit, _ = collect(d)
    f = next(f for f in analyze(sit) if "被掠夺" in f.title)
    assert f.detail == "矿山、农场"


def test_prophet_and_missionary_are_not_builders():
    sit, _ = collect()
    assert empire_status(sit)["builders"] == 0
    assert any("没有建造者" in x or "正在造建造者" in x for x in titles(sit))


def test_city_centre_hp_is_not_a_garrison():
    sit, _ = collect()
    assert any("没驻军" in why for _, _, _, why, _ in buy_plan(sit))


def test_enemy_city_state_counts_as_threat():
    sit, _ = collect()
    assert "荆州 附近有敌军" in titles(sit)


def test_city_can_only_shoot_enemies_in_range():
    sit, _ = collect()
    assert sit.cities[0].attack_targets == ["UNIT_WARRIOR@22,14(100hp)"]


def test_unit_promotion_is_reported_once():
    sit, _ = collect()
    t = titles(sit)
    assert any("个单位可以晋升" in x for x in t) and "单位可以晋升" not in t


def test_notifications_are_for_humans():
    sit, _ = collect()
    note = [f for f in analyze(sit) if f.category == "通知"]
    assert [f.title for f in note] == ["可以更换政体"]
    assert "get_policies" not in note[0].action + note[0].detail


def test_governor_promotion_respects_prerequisites():
    sit, _ = collect()
    f = next(f for f in analyze(sit) if f.title.startswith("总督："))
    assert f.title == "总督：给平加拉升「鉴赏家」"  # 用游戏里的译名；二、三级头衔前置没满足


def test_governor_fallback_without_precise():
    sit, _ = collect(broken={"precise"})
    assert {p.level for p in sit.governors.appointed[0].available_promotions} == {1}
    assert all(c.amenities == 0 for c in sit.cities)  # 读不到就不报，不能乱报
    assert any("宜居度和晋升" in e for e in sit.errors)


def test_dark_age_card_is_never_filler():
    sit, _ = collect()
    text = "".join(f.title + f.detail + f.action for f in analyze(sit))
    assert "孤立主义" not in text and "启示" in text


def test_no_government_is_chiefdom():
    from civ6_advisor.research import _needs

    sit, _ = collect()
    assert sit.government.government_type == ""
    assert "@CIVIC_CODE_OF_LAWS" in _needs(sit, None)


def test_civic_turns_count_progress():
    sit, _ = collect()
    c = next(c for c in sit.tech.available_civics if c.civic_type == "CIVIC_DRAMA_POETRY")
    assert c.turns == 5  # 120 × 剩 50% ÷ 每回合 12


def test_suzerain_63_means_nobody():
    sit, _ = collect()
    f = next(f for f in analyze(sit) if f.title.startswith("使者："))
    assert "宗主是" not in f.detail


def test_pantheon_cost_follows_game():
    d = lines()
    d["precise"] = ["PANCOST|75"]
    sit, _ = collect(d)
    assert sit.pantheon_cost == 75
    assert not any("万神殿" in x for x in titles(sit))


def test_city_query_never_touches_the_queue():
    assert "RemoveAt" not in queries.fallback_cities() and "RemoveAt" not in queries.CITIES_LUA


@pytest.mark.parametrize("key", sorted({k for _, k in MARKS} - {"overview"}))
def test_any_single_read_can_fail(key):
    sit, _ = collect(broken={key})
    analyze(sit)
    assert report.full_brief(sit, analyze(sit))


@pytest.mark.parametrize("key", sorted({k for _, k in MARKS} - {"overview"}))
def test_any_single_read_can_be_empty(key):
    d = lines()
    d[key] = []
    sit, _ = collect(d)
    assert report.full_brief(sit, analyze(sit))


def test_no_city_yet():
    d = lines()
    d["cities"] = []
    d["units"] = ["1|1|开拓者|UNIT_SETTLER|20,14|2/2|100/100|0|0|0||0|0||0||"]
    d["precise"] = d["governors"] = d["rivals"] = d["diplomacy"] = d["threats"] = []
    sit, _ = collect(d)
    assert any("开拓者待落城" in x for x in titles(sit))


def test_negative_growth_does_not_say_nearly_full():
    d = lines()
    d["cities"] = [city(pop=8, housing=9.0, grow=-1)]
    sit, _ = collect(d)
    assert not any("快到住房上限" in x for x in titles(sit))


def test_threat_across_the_map_edge():
    from civ6_advisor.geo import set_wrap

    d = lines()
    d["cities"] = [city(xy="1,14")]
    d["threats"] = ["THREAT|63|Barbarian|UNIT_WARRIOR|82,14|100/100|CS:20|RS:0|dist:3|cs:1|uid:9"]
    d["precise"] = ["WRAP|84"]
    try:
        sit, _ = collect(d)
        f = next(f for f in analyze(sit) if f.title == "长沙 附近有敌军")
        assert "长沙西 3 格" in f.detail
        d["precise"] = ["WRAP|0"]
        sit, _ = collect(d)
        assert "长沙 附近有敌军" not in titles(sit)
    finally:
        set_wrap(0)
