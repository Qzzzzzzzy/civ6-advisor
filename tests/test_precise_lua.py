"""PRECISE_LUA 在 Lua 5.1 里真实执行，确认能跑、单项缺失不影响其他项、不含任何写操作。"""

import re

import pytest

from civ6_advisor.extras import EXTRAS_LUA
from civ6_advisor.facts import FACTS_LUA
from civ6_advisor.precise import PRECISE_LUA, parse_precise

lupa = pytest.importorskip("lupa")
try:
    from lupa import lua51 as rt
except ImportError:  # pragma: no cover
    rt = lupa

STUBS = r"""
_out = {}
print = function(s) table.insert(_out, tostring(s)) end
local function rows(list, key)
  local t = {}
  for i, r in ipairs(list) do r.Index = i; t[r[key] or i] = r end
  return setmetatable(t, {__call = function() local i = 0 return function() i = i + 1 return list[i] end end})
end
GameInfo = {
  Units = {[1] = {Combat = 20}},
  Governors = rows({{GovernorType="GOV_A", Hash=1}, {GovernorType="GOV_B", Hash=2}}, "GovernorType"),
  GovernorPromotionSets = rows({{GovernorType="GOV_A", GovernorPromotion="BASE"}, {GovernorType="GOV_A", GovernorPromotion="L1"},
                                {GovernorType="GOV_A", GovernorPromotion="L2"}}, "x"),
  GovernorPromotions = rows({{GovernorPromotionType="BASE"}, {GovernorPromotionType="L1"}, {GovernorPromotionType="L2"}}, "GovernorPromotionType"),
  GovernorPromotionPrereqs = rows({{GovernorPromotionType="L1", PrereqGovernorPromotion="BASE"},
                                   {GovernorPromotionType="L2", PrereqGovernorPromotion="L1"}}, "x"),
}
local function unit(id, promo) return {GetX=function() return 1 end, GetID=function() return id end, GetType=function() return 1 end, promo=promo} end
UnitCommandTypes = {PROMOTE = 7}
UnitCommandResults = {PROMOTIONS = 3}
UnitManager = {CanStartCommand = function(u, cmd) return u.promo, {[3] = u.promo and {11} or {}} end}
local growth = {GetAmenities=function() return 2 end, GetAmenitiesNeeded=function() return 5 end}
local c = {GetID=function() return 65536 end, GetGrowth=function() return growth end}
Map = {GetGridSize=function() return 84, 54 end, IsWrapX=function() return true end}
Game = {GetLocalPlayer=function() return 0 end, GetReligion=function() return {GetMinimumFaithNextPantheon=function() return 25.0 end} end}
Players = {[0] = {
  GetCities=function() return {Members=function() return ipairs({c}) end} end,
  GetUnits=function() return {Members=function() return ipairs({unit(5, true), unit(6, false)}) end} end,
  GetGovernors=function() return {HasGovernor=function(_, h) return h == 1 end,
    GetGovernor=function() return {HasPromotion=function(_, i) return i == 1 end} end} end,
}}
"""


def run(extra=""):
    lua = rt.LuaRuntime()
    lua.execute(STUBS + extra)
    lua.execute(PRECISE_LUA)
    return list(lua.eval("_out").values())


def test_runs():
    out = run()
    x = parse_precise(out)
    assert x.amenities == {65536: (2, 5)} and x.promotable == {5} and x.pantheon_cost == 25 and x.wrap == 84
    assert x.governors == {"GOV_A": {"L1"}}
    assert out[-1] == "---END---"


def test_base_game_without_governors():
    x = parse_precise(run("\nPlayers[0].GetGovernors = nil"))
    assert x.governors == {} and x.promotable == {5}


@pytest.mark.parametrize("lua", [PRECISE_LUA, EXTRAS_LUA, FACTS_LUA])
def test_read_only(lua):
    assert not re.search(r"Request(Command|Operation|PlayerOperation|Action)|RemoveAt|:Set[A-Z]|:Change[A-Z]|SendWorking", lua)


def test_victory_part_of_extras_runs():
    from civ6_advisor.extras import parse_extras

    lua = rt.LuaRuntime()
    lua.execute(STUBS.replace("local c = ", "c = ") + r"""
Locale = {Lookup = function(s) return s end}
PlayerConfigurations = {}
for i, n in ipairs({"中国", "蒙古", "没见过的"}) do PlayerConfigurations[i - 1] = {GetCivilizationShortDescription = function() return n end} end
Game.IsVictoryEnabled = function(v) return v ~= "VICTORY_DIPLOMATIC" end
local function major(id, sci, to, stay, rel, maj)
  return {GetID = function() return id end,
    GetStats = function() return {GetScienceVictoryPoints = function() return sci end, GetScienceVictoryPointsTotalNeeded = function() return 50 end} end,
    GetCulture = function() return {GetTouristsTo = function() return to end, GetStaycationers = function() return stay end} end,
    GetReligion = function() return {GetReligionTypeCreated = function() return rel end, GetReligionInMajorityOfCities = function() return maj end} end}
end
PlayerManager = {GetAliveMajors = function() return {major(0, 1, 30, 60, 4, 4), major(1, 2, 55, 40, -1, 4), major(2, 0, 3, 70, -1, -1)} end}
Players[0].GetDiplomacy = function() return {HasMet = function(_, i) return i == 1 end} end
Players[0].GetReligion = function() return {GetReligionTypeCreated = function() return 4 end} end
c.IsOriginalCapital = function() return true end
""")
    lua.execute(EXTRAS_LUA)
    x = parse_extras(list(lua.eval("_out").values()))
    assert x.victory_on == ["VICTORY_TECHNOLOGY", "VICTORY_CULTURE", "VICTORY_CONQUEST", "VICTORY_RELIGIOUS"]
    assert [r.name for r in x.victory] == ["中国", "蒙古", ""]  # 没遇见的不写名字
    assert (x.me, x.capitals, x.majors, x.converted) == (0, 1, 3, 2)
    assert x.victory[0].visitors == 30 and x.victory[2].stay == 70 and x.victory[1].diplomatic == 0
