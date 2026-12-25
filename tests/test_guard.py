"""防闪退：不在玩家回合时一律不读；已知会让游戏崩溃的写法不能再出现。"""

import asyncio
import re

import pytest
from real_format import fake_game

from civ6_advisor import gamedb, highlight, queries
from civ6_advisor.civ_info import CIV_IDENTITY_LUA
from civ6_advisor.extras import EXTRAS_LUA
from civ6_advisor.facts import FACTS_LUA
from civ6_advisor.game import collect_situation
from civ6_advisor.guard import CORE_FLAG, GUARD_LUA, MSGS_FLAG, TICK_LUA, CoreBusy, TurnBusy, guard_lua, parse_tick
from civ6_advisor.precise import PRECISE_LUA

lupa = pytest.importorskip("lupa")
try:
    from lupa import lua51 as rt
except ImportError:  # pragma: no cover
    rt = lupa


def code_only(lua: str) -> str:
    return "\n".join(ln.split("--")[0] for ln in lua.splitlines())


OURS = {"facts": FACTS_LUA, "extras": EXTRAS_LUA, "identity": CIV_IDENTITY_LUA, "precise": PRECISE_LUA,
        **{k: v for k, v in vars(queries).items() if k.endswith("_LUA")}, "overview": queries.overview_query(),
        **{f"kb_{n}": gamedb.build_table_lua(n) for n in gamedb._TABLES}}


@pytest.mark.parametrize("name", OURS)
def test_no_known_crashers(name):
    lua = code_only(OURS[name])
    assert "Improvement_ValidResources" not in lua  # 遍历它会 EXCEPTION_ACCESS_VIOLATION
    assert "BUILD_IMPROVEMENT" not in lua  # 反复试探改良设施会弄坏引擎状态
    assert "GetUnitsAt" not in lua  # 坐标可能在地图外
    assert not re.search(r"IsResourceVisible", lua)  # 传 Hash 还是 Index 各环境不一样，传错会越界


def test_fallback_queries_are_made_safe():
    lua = queries.fallback_units()
    assert lua.count("if false then") == 2 and "{{}}" not in lua
    assert 'if ut == "UNIT_BUILDER"' not in lua and 'if ut == "UNIT_MILITARY_ENGINEER"' not in lua
    for lua in (lua, queries.fallback_cities()):
        assert lua.count("Map.GetUnitsAt(tx, ty)") == lua.count("Map.GetPlot(tx, ty) and Map.GetUnitsAt(tx, ty)") > 0


def test_nothing_is_read_outside_the_players_turn():
    g = fake_game()
    g._gs.conn.my_turn = False
    with pytest.raises(TurnBusy):
        asyncio.run(collect_situation(g))
    assert g._gs.conn.sent == []


def test_ending_the_turn_midway_stops_reading():
    g = fake_game()
    conn = g._gs.conn
    answer = conn._answer

    def stop_after_three(code):
        out = answer(code)
        if len(conn.sent) >= 3:
            conn.my_turn = False
        return out

    conn._answer = stop_after_three
    with pytest.raises(TurnBusy):
        asyncio.run(collect_situation(g))
    assert len(conn.sent) == 3


def test_tick_is_tiny():
    g = fake_game()
    assert asyncio.run(g.tick())[:2] == (60, True)
    g._gs.conn.my_turn = False
    assert asyncio.run(g.tick())[:2] == (60, False)
    assert parse_tick(["TICK|-1|0|1"]) is None and parse_tick([]) is None
    assert "GetPlot" not in TICK_LUA and "GameInfo" not in TICK_LUA


def run(lua_code: str, active: str) -> list[str]:
    lua = rt.LuaRuntime()
    lua.execute(f"""
_out = {{}}
print = function(s) table.insert(_out, tostring(s)) end
Game = {{GetLocalPlayer = function() return 0 end, GetCurrentGameTurn = function() return 7 end}}
Players = {{[0] = {{IsTurnActive = {active}}}}}
""")
    lua.execute(lua_code)
    return list(lua.eval("_out").values())


def test_guard_runs_in_lua():
    body = GUARD_LUA + 'print("DATA")'
    assert run(body, "function() return true end") == ["DATA"]
    assert run(body, "function() return false end") == ["CIV6ADV_BUSY", "---END---"]
    assert run(body, "nil") == ["DATA"]  # 没有这个接口时照常读
    assert run(TICK_LUA, "function() return false end")[0] == "TICK|0|7|0|-1|-1|"  # 没有的接口报 -1，不出错


def test_core_flags_run_in_lua():
    body = guard_lua([CORE_FLAG, MSGS_FLAG]) + 'print("DATA")'
    yes = "function() return true end"
    assert run(body, yes) == ["DATA"]  # 这个版本没有 UI.IsGameCoreBusy：照常读
    lua = "UI = {IsGameCoreBusy = function() return %s end, IsProcessingMessages = function() return %s end}\n" + body
    assert run(lua % ("false", "false"), yes) == ["DATA"]
    assert run(lua % ("true", "false"), yes) == run(lua % ("false", "true"), yes) == ["CIV6ADV_CORE", "---END---"]


def test_waits_a_moment_when_the_core_is_busy(monkeypatch):
    from civ6_advisor import link

    g = fake_game()
    conn = g._gs.conn
    asyncio.run(g.tick())
    assert conn.flags == {CORE_FLAG, MSGS_FLAG}  # 见过「不忙」，以后就信它
    conn.core_busy = 2
    asyncio.run(g.get_units())
    assert conn.core_busy == 0 and [k for k, _ in conn.sent] == ["units"]
    monkeypatch.setattr(link, "CORE_WAIT", 0.0)
    conn.core_busy = 99
    with pytest.raises(CoreBusy):
        asyncio.run(g.get_units())


def test_a_busy_flag_that_never_clears_is_ignored(monkeypatch):
    """万一某个版本的标志总说自己在忙：等到头两次以后不再理它，不能一直读不到。"""
    from civ6_advisor import link

    monkeypatch.setattr(link, "CORE_WAIT", 0.0)
    g = fake_game()
    conn = g._gs.conn
    asyncio.run(g.tick())
    conn.core_busy = 10**6
    for _ in range(2):
        with pytest.raises(CoreBusy):
            asyncio.run(g.get_units())
    assert len(asyncio.run(g.get_units())) == 3
    conn.core_busy = 0
    asyncio.run(g.tick())
    assert conn.flags == set()


def test_a_read_that_freezes_the_game_is_dropped():
    """哪一项两次都让游戏停好几秒，这次运行就不再读它。"""
    g = fake_game()
    conn = g._gs.conn
    answer = conn._answer

    def slow(code):
        out = answer(code)
        conn.last_cost = 4.0 if conn.sent[-1][0] in ("diplomacy", "cities") else 0.02
        return out

    conn._answer = slow
    for _ in range(2):
        assert asyncio.run(collect_situation(g)).diplomacy
    n = len(conn.sent)
    sit = asyncio.run(collect_situation(g))
    again = {k for k, _ in conn.sent[n:]}
    assert "diplomacy" not in again and "cities" in again and any("外交" in e for e in sit.errors)  # 城市这种必需的照读


def test_loading_another_save_forgets_everything():
    g = fake_game()
    conn = g._gs.conn
    conn.data["extras"].append("DEDON|COMMEMORATION_INFRASTRUCTURE")  # 着力点选好了，才能沿用
    asyncio.run(g.tick())
    first = asyncio.run(collect_situation(g))
    n = len(conn.sent)
    conn.turn += 1
    asyncio.run(g.tick())
    asyncio.run(collect_situation(g))
    again = [k for k, _ in conn.sent[n:]]
    assert first.civ and "identity" not in again and "rivals" not in again and "extras" not in again  # 不变的、变化慢的沿用
    conn.seed = "8"
    asyncio.run(g.tick())
    assert conn.states_stale
    n = len(conn.sent)
    asyncio.run(collect_situation(g))
    assert {"identity", "rivals", "extras"} <= {k for k, _ in conn.sent[n:]}


def test_long_queries_still_compile_with_the_guard():
    from civ6_advisor.geo import Plot
    from civ6_advisor.link import wrap_print

    lua = rt.LuaRuntime()
    compile_ = lua.eval("function(s) return loadstring(s) ~= nil end")
    for name, q in {**OURS, "cities": queries.fallback_cities(), "units": queries.fallback_units(),
                    "look": highlight.build_look(Plot(1, 1, "city"))}.items():
        assert compile_(wrap_print(7) + guard_lua([CORE_FLAG, MSGS_FLAG]) + q), name
