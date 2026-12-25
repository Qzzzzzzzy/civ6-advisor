"""防闪退：不在玩家回合时一律不读；已知会让游戏崩溃的写法不能再出现。"""

import asyncio
import re

import pytest
from real_format import fake_game

from civ6_advisor import gamedb, highlight
from civ6_advisor.civ_info import CIV_IDENTITY_LUA
from civ6_advisor.extras import EXTRAS_LUA
from civ6_advisor.facts import FACTS_LUA
from civ6_advisor.game import cities_query, collect_situation, units_query
from civ6_advisor.guard import GUARD_LUA, TICK_LUA, TurnBusy, parse_tick
from civ6_advisor.precise import PRECISE_LUA

lupa = pytest.importorskip("lupa")
try:
    from lupa import lua51 as rt
except ImportError:  # pragma: no cover
    rt = lupa


def code_only(lua: str) -> str:
    return "\n".join(ln.split("--")[0] for ln in lua.splitlines())


OURS = {"facts": FACTS_LUA, "extras": EXTRAS_LUA, "identity": CIV_IDENTITY_LUA, "precise": PRECISE_LUA,
        **{f"kb_{n}": gamedb.build_table_lua(n) for n in gamedb._TABLES}}


@pytest.mark.parametrize("name", OURS)
def test_no_known_crashers(name):
    lua = code_only(OURS[name])
    assert "Improvement_ValidResources" not in lua  # 遍历它会 EXCEPTION_ACCESS_VIOLATION
    assert "CanStartOperation" not in lua
    assert not re.search(r"IsResourceVisible", lua)  # 传 Hash 还是 Index 各环境不一样，传错会越界


def test_units_query_does_not_probe_improvements():
    lua = units_query()
    assert lua.count("if false then") == 2
    assert 'if ut == "UNIT_BUILDER"' not in lua and 'if ut == "UNIT_MILITARY_ENGINEER"' not in lua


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
    assert asyncio.run(g.tick()) == (60, True)
    g._gs.conn.my_turn = False
    assert asyncio.run(g.tick()) == (60, False)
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
    assert run(TICK_LUA, "function() return false end")[0] == "TICK|0|7|0"


def test_long_queries_still_compile_with_the_guard():
    lua = rt.LuaRuntime()
    compile_ = lua.eval("function(s) return loadstring(s) ~= nil end")
    for name, q in {**OURS, "cities": cities_query(), "units": units_query(),
                    "look": highlight.build_look(__import__("civ6_advisor.geo", fromlist=["Plot"]).Plot(1, 1, "city"))}.items():
        assert compile_(GUARD_LUA + q), name
