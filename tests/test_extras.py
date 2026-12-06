"""补充数据：Lua 真实执行（模拟游戏接口）、解析、规则。"""

import pytest

from civ6_advisor.extras import EXTRAS_LUA, parse_extras
from civ6_advisor.mock import mock_situation
from civ6_advisor.report import full_brief
from civ6_advisor.rules import analyze


def _titles(sit):
    return [f.title for f in analyze(sit)]


def test_mock_extras_rules():
    sit = mock_situation()
    t = _titles(sit)
    assert any("商路还有" in x for x in t)
    assert any("多余的奢侈品" in x and "丝绸" in x for x in t)
    assert any("交易快到期" in x for x in t)
    assert any("希帕提娅" in x for x in t)  # 52/60，每回合 4，2 回合
    assert "贸易 / 大人物 / 资源" in full_brief(sit, analyze(sit))


def test_idle_trader_and_recruit():
    sit = mock_situation()
    sit.extras = parse_extras(["TRADE|2|0|1", "GP|GREAT_PERSON_CLASS_ENGINEER|伊姆霍特普|60|61|3|true"], 70)
    t = _titles(sit)
    assert any("商人没在跑商路" in x for x in t)
    assert any("可以招募大工程师" in x for x in t)


def test_strategic_full_and_short():
    sit = mock_situation()
    sit.extras = parse_extras(["STRAT|RESOURCE_IRON|50|50|3|0", "STRAT|RESOURCE_NITER|2|50|0|2"], 70)
    t = _titles(sit)
    assert any("铁" in x and "满了" in x for x in t) or any("满了" in x for x in t)
    assert any("快不够了" in x for x in t)


def test_no_extras_is_quiet():
    sit = mock_situation()
    sit.extras = None
    assert not any("商路" in x or "大人物" in x for x in _titles(sit))


def test_parse_ignores_garbage():
    x = parse_extras(["GP|bad", "TRADE|x|y|z", "LUX|RESOURCE_SILK|abc", "ERR|no player"])
    assert x.great_people == [] and x.luxuries.get("RESOURCE_SILK") == 0


lupa = pytest.importorskip("lupa")
try:
    from lupa import lua51 as rt
except ImportError:  # pragma: no cover
    rt = lupa

STUBS = r"""
_out = {}
print = function(s) table.insert(_out, tostring(s)) end
local function tbl(rows, key)
  local t = {}
  for i, r in ipairs(rows) do r.Index = i - 1; t[r[key]] = r; t[i - 1] = r end
  setmetatable(t, {__call = function() local i = 0 return function() i = i + 1 return rows[i] end end})
  return t
end
GameInfo = {
  Units = tbl({{UnitType="UNIT_TRADER", MakeTradeRoute=true}, {UnitType="UNIT_WARRIOR"}}, "UnitType"),
  GreatPersonClasses = tbl({{GreatPersonClassType="GREAT_PERSON_CLASS_SCIENTIST"}}, "GreatPersonClassType"),
  GreatPersonIndividuals = tbl({{GreatPersonIndividualType="GREAT_PERSON_INDIVIDUAL_HYPATIA", Name="希帕提娅"}}, "GreatPersonIndividualType"),
  Resources = tbl({{ResourceType="RESOURCE_IRON", ResourceClassType="RESOURCECLASS_STRATEGIC"},
                   {ResourceType="RESOURCE_SILK", ResourceClassType="RESOURCECLASS_LUXURY"},
                   {ResourceType="RESOURCE_WHEAT", ResourceClassType="RESOURCECLASS_BONUS"}}, "ResourceType"),
}
Locale = {Lookup = function(s) return s end}
DealItemTypes = {RESOURCES = 1, GOLD = 2, AGREEMENTS = 3}
local function unit(t, x) return {GetType=function() return t end, GetX=function() return x end} end
local item = {GetEndTurn=function() return 32 end, GetType=function() return 1 end,
              GetFromPlayerID=function() return 1 end, GetAmount=function() return 1 end,
              GetValueType=function() return 1 end}
local deal = {Items=function() local i = 0 return function() i = i + 1 if i == 1 then return item end end end}
DealManager = {GetPlayerDeals = function(a, b) if b == 1 then return {deal} end return {} end}
Game = {GetLocalPlayer=function() return 0 end, GetCurrentGameTurn=function() return 30 end,
  GetGreatPeople=function() return {
    GetTimeline=function() return {{Class=0, Individual=0, Cost=60, Claimant=-1}, {Class=0, Individual=0, Cost=90, Claimant=1}} end,
    CanRecruitPerson=function() return false end} end}
Players = {[0] = {
  GetTrade=function() return {GetOutgoingRouteCapacity=function() return 2 end,
                              GetNumOutgoingRoutes=function() return 1 end} end,
  GetUnits=function() return {Members=function() return ipairs({unit(0, 3), unit(1, 4), unit(0, -9999)}) end} end,
  GetGreatPeoplePoints=function() return {GetPointsTotal=function() return 52 end,
                                          GetPointsPerTurn=function() return 4 end} end,
  GetResources=function() return {
    GetResourceAmount=function(_, i) return ({[0]=20, [1]=2, [2]=5})[i] end,
    GetResourceStockpileCap=function() return 50 end,
    GetResourceAccumulationPerTurn=function() return 2 end,
    GetUnitResourceDemandPerTurn=function() return 1 end} end,
  GetDiplomacy=function() return {HasMet=function(_, i) return i == 1 end} end,
}}
PlayerManager = {GetAliveMajors=function() return {{GetID=function() return 0 end}, {GetID=function() return 1 end}} end}
PlayerConfigurations = {[1] = {GetCivilizationShortDescription=function() return "阿兹特克" end}}
"""


def test_extras_lua_runs():
    lua = rt.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(STUBS)
    lua.execute(EXTRAS_LUA)
    out = lua.eval("_out")
    lines = [out[i] for i in range(1, len(out) + 1)]
    x = parse_extras(lines, 30)
    assert (x.trade_capacity, x.trade_active, x.traders) == (2, 1, 1)
    assert len(x.great_people) == 1 and x.great_people[0].name == "希帕提娅" and x.great_people[0].turns_left == 2
    assert x.great_people[0].individual == "GREAT_PERSON_INDIVIDUAL_HYPATIA"
    assert x.strategic[0].resource == "RESOURCE_IRON" and x.strategic[0].cap == 50
    assert x.luxuries == {"RESOURCE_SILK": 2}
    d = x.deals[0]
    assert d.partner == "阿兹特克" and d.kind == "RESOURCE" and not d.from_me and d.resource == "RESOURCE_SILK" and d.turns_left == 2


def test_gp_individual_and_star_tip():
    sit = mock_situation()
    hy = sit.extras.great_people[0]
    assert hy.individual.endswith("HYPATIA")
    t = _titles(sit)
    assert any(x.startswith("值得抢") and "希帕提娅" in x for x in t)


def test_weak_wonder_warning():
    sit = mock_situation()
    sit.cities[0].currently_building = "BUILDING_STONEHENGE"
    f = [x for x in analyze(sit) if "社区评价偏低" in x.title]
    assert f and "开拓者" in f[0].detail + f[0].action
    sit.cities[0].currently_building = "BUILDING_PYRAMIDS"
    assert not [x for x in analyze(sit) if "社区评价偏低" in x.title]


def test_topic_guides_loaded():
    from civ6_advisor.kb import KnowledgeBase

    kb = KnowledgeBase()
    names = {e.name for e in kb.entries if e.kind == "GUIDE"}
    for want in ("各区域相邻加成速查", "评价低的奇观", "值得抢的伟人", "常见错误：经济和城市", "文化胜利：具体步骤", "和 AI 交易"):
        assert want in names, want
    hits = kb.guides_for({"奇观", "开局"})
    assert hits
