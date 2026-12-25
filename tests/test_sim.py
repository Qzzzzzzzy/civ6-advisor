"""对着假的游戏把每条查询真的跑一遍：Lua 能不能执行、读得对不对、有多重、会不会碰到危险的接口。"""

import asyncio
from dataclasses import asdict

import pytest
from civ_mcp import lua as lq
from simgame import FakeTuner, SimGame

from civ6_advisor import gamedb, highlight
from civ6_advisor import link as lk
from civ6_advisor import queries as q
from civ6_advisor import report, steplog
from civ6_advisor.civ_info import CIV_IDENTITY_LUA
from civ6_advisor.extras import EXTRAS_LUA
from civ6_advisor.facts import FACTS_LUA
from civ6_advisor.game import ReadOnlyGame, collect_situation, refresh_parts
from civ6_advisor.geo import Plot
from civ6_advisor.precise import PRECISE_LUA
from civ6_advisor.rules import analyze
from civ6_advisor.skips import Skips

RULESETS = ["standard", "rise_and_fall", "gathering_storm"]
CORE, UI = 2, 5  # SimGame.PLAY 里两个环境的编号

IN_UI = {
    "overview": q.overview_query(), "overview_light": q.overview_query(False), "cities": q.CITIES_LUA, "units": q.UNITS_LUA,
    "threats": q.THREATS_LUA, "tech": q.TECH_LUA, "settle": q.SETTLE_LUA, "hints": q.HINTS_LUA, "sync": q.SYNC_LUA,
    "plain_cities": q.fallback_cities(), "plain_units": q.fallback_units(), "diplomacy": lq.build_diplomacy_query(),
    "notifications": lq.build_notifications_query(), "rivals": lq.build_rival_snapshot_query(), "policies": lq.build_policies_query(),
    "governors": lq.build_governors_query(), "city_states": lq.build_city_states_query(), "identity": CIV_IDENTITY_LUA,
    "facts": FACTS_LUA, "pantheon": lq.build_pantheon_status_query(), "precise": PRECISE_LUA, "extras": EXTRAS_LUA,
    "production": lq.build_city_production_query(65536), "district": lq.build_district_advisor_query(65536, "DISTRICT_HOLY_SITE"),
    "look": highlight.build_look(Plot(3, 3, "city")), **{f"kb_{n}": gamedb.build_table_lua(n) for n in gamedb._TABLES},
}


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setattr(steplog, "_write", lambda line: None)
    monkeypatch.setattr(lk, "GAP_MIN", 0.0)
    monkeypatch.setattr(lk, "GAP_MAX", 0.0)
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))


def text(g: SimGame, code: str, where: int = UI) -> list[str]:
    out = g.run(where, code)
    assert out and not out[-1].startswith("ERR"), out[-1]
    assert out[-1].endswith("---END---")
    return [ln.split(": ", 1)[1] for ln in out[:-1]]


@pytest.mark.parametrize("name", IN_UI)
@pytest.mark.parametrize("mode", RULESETS)
def test_every_query_runs_and_changes_nothing(mode, name):
    g = SimGame(mode)
    if mode == "standard" and name in ("governors", "kb_religion"):  # 原版没有总督
        assert "ERR:UNSUPPORTED" in text(g, IN_UI[name])[0] if name == "governors" else text(g, IN_UI[name])
    else:
        text(g, IN_UI[name])
    assert g.cost()["writes"] == 0
    # SimGame 里：问地图外的格子、遍历会崩溃的表、传错 Hash、参数里嵌套表，都会报错


@pytest.mark.parametrize("mode", RULESETS)
def test_own_queries_agree_with_civ6_mcp(mode):
    """自己写的几条查询和 civ6-mcp 的原版读出同样的内容。"""
    g = SimGame(mode)
    same = [(q.UNITS_LUA, q.fallback_units(), UI, lq.parse_units_response),
            (q.THREATS_LUA, lq.build_threat_scan_query(), CORE, lq.parse_threat_scan_response),
            (q.CITIES_LUA, q.fallback_cities(), UI, lambda x: lq.parse_cities_response(x)[0])]
    for mine, theirs, where, parse in same:
        a, b = ([asdict(x) for x in parse(lines)] for lines in (text(g, mine), text(g, theirs, where)))
        for x, y in zip(a, b):
            if "unimproved_resources" in x:  # 原版会把还没研究出来的资源也列出来，唯一故意不一样的地方
                assert set(x.pop("unimproved_resources")) <= set(y.pop("unimproved_resources"))
        assert a and a == b
    a, b = (lq.parse_tech_civics_response(text(g, x, w)) for x, w in ((q.TECH_LUA, UI), (lq.build_tech_civics_query(), CORE)))
    assert {t.tech_type: (t.cost, t.progress_pct, t.turns, t.boosted, t.boost_desc, t.prereqs) for t in a.available_techs} == \
        {t.tech_type: (t.cost, t.progress_pct, t.turns, t.boosted, t.boost_desc, t.prereqs) for t in b.available_techs}
    assert {c.civic_type: (c.cost, c.prereqs) for c in a.available_civics} == {c.civic_type: (c.cost, c.prereqs) for c in b.available_civics}
    assert (a.completed_tech_count, a.completed_civic_count, a.current_research) == (b.completed_tech_count, b.completed_civic_count, b.current_research)
    assert {x.tech_type for x in a.locked_techs or []} == {x.tech_type for x in b.locked_techs or []}


def test_unlocks_leave_out_other_civs_units():
    a = lq.parse_tech_civics_response(text(SimGame(), q.TECH_LUA))
    writing = next(t for t in a.available_techs if t.tech_type == "TECH_WRITING")
    assert "图书馆" in writing.unlocks and "UNIQUE" not in "".join(t.unlocks for t in a.available_techs)


def test_unseen_resources_are_not_leaked():
    g = SimGame()
    g.do("local d = SIM.P(11, 19) d.res, d.water, d.mountain, d.dist, d.owner = GameInfo.Resources.RESOURCE_NITER.Index, false, false, -1, 0")
    cities = lq.parse_cities_response(text(g, q.CITIES_LUA))[0]
    assert not any("NITER" in r for c in cities for r in c.unimproved_resources)
    g.do("SIM.players[0].techs.TECH_MILITARY_ENGINEERING = true")
    cities = lq.parse_cities_response(text(g, q.CITIES_LUA))[0]
    assert any("NITER@11" in r for c in cities for r in c.unimproved_resources)


@pytest.mark.parametrize("missing", [(), ("Map.GetContinentPlotsWaterAvailability",),
                                     ("Map.GetContinentPlotsWaterAvailability", "InGame.Plot.IsFreshWater", "Plot.IsLake")])
def test_settle_spots_are_places_the_game_allows(missing):
    g = SimGame(missing=missing)
    spots = lq.parse_settle_advisor_response(text(g, q.SETTLE_LUA))
    assert len(spots) == 10
    ok = {}
    for kind, idx in zip(("fresh", "coast", "none"), g.lua.eval("function() return SIM.water() end")()):
        ok |= {(i % 84, i // 84): kind for i in idx.values()}
    for s in spots:
        assert (s.x, s.y) in ok
        if not missing:
            assert s.water_type == ok[s.x, s.y]


def test_settle_scores_match_civ6_mcp_where_both_look():
    g = SimGame()
    theirs = {(s.x, s.y): s for s in lq.parse_settle_advisor_response(text(g, lq.build_global_settle_scan(), CORE))}
    mine = {(s.x, s.y): s for s in lq.parse_settle_advisor_response(text(g, q.SETTLE_LUA))}
    both = theirs.keys() & mine.keys()
    assert len(both) >= 5
    for k in both:
        a, b = theirs[k], mine[k]
        assert abs(a.score - b.score) < .06 and (a.total_food, a.total_prod, a.defense_score) == (b.total_food, b.total_prod, b.defense_score)
        assert sorted(a.resources) == sorted(b.resources)


def test_reading_is_light():
    """记着每条查询大概多重：以后谁不小心写出扫全图的循环，这里会报。"""
    g = SimGame()

    def cost(code, where=UI):
        g.reset_cost()
        text(g, code, where)
        c = g.cost()
        return c["calls"] + c["rows"]

    assert cost(q.overview_query(False)) * 40 < cost(lq.build_overview_query())
    assert cost(q.SETTLE_LUA) * 10 < cost(lq.build_global_settle_scan(), CORE)
    assert cost(q.TECH_LUA) * 2 < cost(lq.build_tech_civics_query(), CORE)
    assert cost(q.SYNC_LUA) < 100
    for name, limit in {"units": 600, "threats": 600, "cities": 4000, "facts": 9000, "precise": 400, "hints": 400}.items():
        assert cost(IN_UI[name]) < limit, name


# ------------------------------------------------------------------ 走完整的 TCP


def with_game(fn, mode="gathering_storm", missing=(), **kw):
    async def run():
        async with FakeTuner(SimGame(mode, missing), **kw) as t:
            game = ReadOnlyGame("127.0.0.1", t.port, skips=Skips())
            try:
                return await fn(t, game)
            finally:
                await game.close()

    return asyncio.run(asyncio.wait_for(run(), 60))


@pytest.mark.parametrize("mode", RULESETS)
def test_whole_turn_over_the_wire(mode):
    async def go(t, game):
        assert (await game.tick())[:2] == (60, True)
        sit = await collect_situation(game)
        assert [e for e in sit.errors if not e.startswith("总督：")] == [] and game._plain == set()
        assert [c.name for c in sit.cities] == ["长沙", "荆州", "洛阳", "成都", "蓟"] and len(sit.units) == 6
        assert sit.cities[0].amenities == 1 and sit.cities[0].attack_targets == []  # 蛮族在 3 格外，城市打不到
        assert next(u for u in sit.units if u.unit_type == "UNIT_ARCHER").targets == ["UNIT_WARRIOR@8,23(60hp)"]
        assert next(u for u in sit.units if u.unit_type == "UNIT_WARRIOR").needs_promotion
        assert set(sit.production_options) >= {c.city_id for c in sit.cities if c.currently_building == "nothing"}
        assert sit.hints.techs[0] == "TECH_MASONRY" and sit.hints.settle and sit.hints.builds[65536][0] == "BUILDING_MONUMENT"
        assert sit.settle_spots and sit.facts.resources
        assert t.game.cost()["writes"] == 0 and not any(name == "GameCore_Tuner" for name, _ in t.game.log)  # 全在界面环境里读
        assert t.overlaps == 0 and t.connections == 1
        findings = analyze(sit)
        assert findings and "游戏自带顾问的推荐" in report.full_brief(sit, findings)
        return sit

    sit = with_game(go, mode, chunk=True, noise=True)
    assert (sit.governors is not None) == (mode != "standard")


def test_falls_back_when_the_game_lacks_something():
    """某个版本没有我们用的接口：自动换回 civ6-mcp 的读法，之后不再试。"""
    async def go(t, game):
        await game.tick()
        sit = await collect_situation(game)
        assert game._plain == {"城市"} and not any(e.startswith("城市") for e in sit.errors) and len(sit.cities) == 5
        await collect_situation(game)
        assert sum(c.endswith(q.CITIES_LUA) for _, c in t.game.log) == 1

    async def broken(t, game):
        t.game.do("""
          local real = GameInfo.Units
          GameInfo.Units = setmetatable({}, {__call = function() return real() end,
            __index = function(_, k) if type(k) == "number" and math.abs(k) > 1000 then error("这个版本不能用 Hash 查") end return real[k] end})""")
        await go(t, game)

    with_game(broken)


def test_partial_refresh_only_rereads_what_changed():
    async def go(t, game):
        await game.tick()
        sit = await collect_situation(game)
        before = await game.get_sync()
        t.game.do("SIM.cities[1].item = 'BUILDING_WALLS' SIM.players[0].research = 'TECH_MASONRY'")
        after = await game.get_sync()
        changed = {k for k in after if after[k] != before[k]}
        assert changed == {"cities", "tech"}
        t.game.log.clear()
        new = await refresh_parts(game, sit, changed)
        assert new.cities[0].currently_building == "BUILDING_WALLS" and new.tech.current_research == "石工术"
        assert new.cities[0].amenities == 1 and new.diplomacy is sit.diplomacy and new.facts is sit.facts
        assert sit.cities[0].currently_building == "nothing"  # 旧的那份没被改
        assert len(t.game.log) <= 8
        # 建造者没了、开拓者落城了
        t.game.do("SIM.kill(SIM.units[4]) SIM.addCity(0, 20, 22, '新城', {})")
        now = await game.get_sync()
        new2 = await refresh_parts(game, new, {k for k in now if now[k] != after[k]})
        assert len(new2.cities) == 6 and new2.settle_spots == [] and new2.cities[-1].city_id in new2.production_options

    with_game(go)


def test_explored_share_is_kept_between_scans():
    async def go(t, game):
        await game.tick()
        a = await game.get_game_overview()
        assert 0 < a.explored_land < a.total_land
        t.game.do("TURN = 61")
        await game.tick()
        t.game.log.clear()
        b = await game.get_game_overview()
        assert (b.explored_land, b.total_land) == (a.explored_land, a.total_land)
        assert "GetPlotCount" not in t.game.log[-1][1]
        t.game.do("TURN = 72")
        await game.tick()
        await game.get_game_overview()
        assert "GetPlotCount" in t.game.log[-1][1]

    with_game(go)


def test_map_marks_and_camera():
    async def go(t, game):
        await game.tick()
        h = highlight.Highlighter(game.conn)
        plots = [Plot(12, 20, "settle", "建城"), Plot(11, 22, "improve", "农场")]
        assert "pins:2" in await h.show(plots) and t.game.g.SIM.look == "12,20"
        await h.clear()
        assert len(t.game.g.SIM.pins) == 0
        assert "look" in await h.look(Plot(5, 5, "city"))
        assert "look" not in await h.look(Plot(5, 500, "city"))  # 地图外的坐标不去看

    with_game(go)
