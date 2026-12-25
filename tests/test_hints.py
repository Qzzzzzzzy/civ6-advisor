"""游戏自带顾问的推荐：和我们一致时更有把握，我们没主意时听它的。"""

import copy

from civ_mcp import lua as lq

from civ6_advisor.mock import mock_situation
from civ6_advisor.production import suggest_for_city
from civ6_advisor.queries import Hints, parse_hints
from civ6_advisor.research import tracks
from civ6_advisor.rules import analyze


def test_parse():
    h = parse_hints(["HTECH|TECH_A|10", "HTECH|TECH_B|90.5", "HCIVIC|CIVIC_C|3", "HBUILD|65536|UNIT_X", "HIMP|7|3|4|IMPROVEMENT_FARM",
                     "HSETTLE|8|9", "HIMP|坏的", "HTECH|TECH_D"])
    assert h.techs == ["TECH_B", "TECH_A"] and h.civics == ["CIVIC_C"] and h.builds == {65536: ["UNIT_X"]}
    assert h.improve == {7: [(3, 4, "IMPROVEMENT_FARM")]} and h.settle == [(8, 9)]


def test_agreement_is_a_small_nudge_not_a_takeover():
    sit = mock_situation()
    c = next(c for c in sit.cities if c.city_id in sit.production_options)
    plain = suggest_for_city(sit, c)
    last = plain[-1]
    sit.hints = Hints(builds={c.city_id: [last.item]})
    now = suggest_for_city(sit, c)
    assert next(s for s in now if s.item == last.item).score == last.score + 4
    assert "游戏自带顾问也推荐" in next(s for s in now if s.item == last.item).reasons
    assert now[0].item == plain[0].item or plain[0].score - last.score < 4


def test_used_when_we_have_no_idea():
    sit = mock_situation()
    c = next(c for c in sit.cities if c.city_id in sit.production_options)
    sit.production_options[c.city_id] = [lq.ProductionOption("BUILDING", "BUILDING_SEWER_X", 100, 5)]
    assert suggest_for_city(sit, c) == []
    sit.hints = Hints(builds={c.city_id: ["BUILDING_SEWER_X"]})
    assert [s.item for s in suggest_for_city(sit, c)] == ["BUILDING_SEWER_X"]


def test_research_reason():
    sit = mock_situation()
    t = tracks(sit)[0].picks[-1]
    sit.hints = Hints(techs=[t.type])
    p = next(p for p in tracks(sit)[0].picks if p.type == t.type)
    assert "游戏自带顾问也推荐" in p.reasons and abs(p.score - t.score - 4) < 1e-6


def test_builder_gets_ordinary_tiles_when_resources_are_done():
    sit = copy.deepcopy(mock_situation())
    sit.facts.resources = []
    b = next((u for u in sit.units if "BUILDER" in u.unit_type), None)
    if b is None:
        b = copy.deepcopy(sit.units[0])
        b.unit_type, b.unit_id, b.build_charges = "UNIT_BUILDER", 777, 3
        sit.units.append(b)
    c = sit.cities[0]
    assert not any("普通地块" in f.title for f in analyze(sit))
    sit.hints = Hints(improve={b.unit_id: [(c.x + 1, c.y, "IMPROVEMENT_FARM"), (c.x + 1, c.y, "IMPROVEMENT_FARM")]})
    f = next(f for f in analyze(sit) if "普通地块" in f.title)
    assert f.action.count("修农场") == 1 and (f.plots[0].x, f.plots[0].y) == (c.x + 1, c.y)


def test_settle_spot_the_game_also_likes():
    sit = mock_situation()
    assert sit.settle_spots
    second = sit.settle_spots[1]
    second.score = sit.settle_spots[0].score * 0.95
    if not any("SETTLER" in u.unit_type for u in sit.units):
        u = copy.deepcopy(sit.units[0])
        u.unit_type, u.unit_id = "UNIT_SETTLER", 778
        sit.units.append(u)
    sit.hints = Hints(settle=[(second.x, second.y)])
    f = next(f for f in analyze(sit) if "待落城" in f.title)
    assert f.action.index("游戏自带顾问也推荐") < f.action.index("2号")
    sit.settle_spots = []
    f = next(f for f in analyze(sit) if "待落城" in f.title)
    assert "游戏自带顾问推荐：" in f.action
