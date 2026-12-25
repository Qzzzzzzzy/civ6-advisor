"""时代、砍树、区域打折、省心模式，以及没有 DLC（原版）时的表现。"""

import asyncio

import pytest
from civ_mcp.lua._helpers import SENTINEL

from civ6_advisor import game as g
from civ6_advisor.extras import EXTRAS_LUA, Dedication, DistrictCount, Extras, parse_extras
from civ6_advisor.facts import FACTS_LUA, ChopTile
from civ6_advisor.mock import mock_situation
from civ6_advisor.rules import analyze


def _find(sit, word):
    return [f for f in analyze(sit) if word in f.title]


def _x(done, unlocked, placed):
    x = Extras()
    names = ["CAMPUS", "HOLY_SITE", "COMMERCIAL_HUB", "THEATER"]
    for i, n in enumerate(names):
        x.districts.append(DistrictCount(f"DISTRICT_{n}", i < unlocked, placed[i], done[i], 40))
    return x


def test_every_lua_ends_with_sentinel():
    """漏了结束标记，连接层会白等到超时。"""
    for code in (EXTRAS_LUA, FACTS_LUA):
        assert code.rstrip().endswith(f'print("{SENTINEL}")')


def test_discount_formula():
    # 解锁 3 种，建成 2 学院 + 1 圣地：3/3=1 > 0 → 只有商业中心打折
    assert [d.type for d in _x([2, 1, 0, 0], 3, [2, 1, 0, 0]).discounted()] == ["DISTRICT_COMMERCIAL_HUB"]
    # 建成总数不够解锁种类数：没有折扣
    assert _x([1, 1, 0, 0], 3, [1, 1, 0, 0]).discounted() == []
    # 放下还没造完的也算占用名额
    assert _x([2, 1, 0, 0], 3, [2, 1, 1, 0]).discounted() == []
    # 平均 6/3=2 > 1：已有 1 个的那种也打折
    assert [d.type for d in _x([4, 1, 1, 0], 3, [4, 1, 1, 0]).discounted()] == ["DISTRICT_HOLY_SITE", "DISTRICT_COMMERCIAL_HUB"]


def test_golden_locked_in_and_close():
    s = mock_situation()
    s.overview.era_score = 40  # 门槛 36，还剩 8 回合
    assert _find(s, "黄金时代稳了")
    s.overview.era_score = 33
    f = _find(s, "再拿 3 分就进黄金时代")
    assert f and "现在能做的" in f[0].action
    s.extras.age = "DARK"
    assert _find(s, "再拿 3 分就进英雄时代")


def test_dark_age_risk():
    s = mock_situation()
    s.overview.era_score = 15
    assert _find(s, "还差 9 分才能避开黑暗时代")


def test_dedication_pick_and_faith_buy():
    s = mock_situation()
    s.extras.age, s.extras.ded_allowed, s.extras.ded_active = "GOLDEN", 1, []
    s.extras.ded_choices = [Dedication("COMMEMORATION_MILITARY", "拿起武器", "", ""),
                            Dedication("COMMEMORATION_INFRASTRUCTURE", "雄伟壮丽", "", "")]
    s.overview.faith = 300
    assert "雄伟壮丽" in _find(s, "着力点选")[0].title
    s.extras.ded_active = ["COMMEMORATION_INFRASTRUCTURE"]
    assert not _find(s, "着力点选")
    assert _find(s, "信仰：直接买")


def test_chop_only_when_it_saves_turns():
    s = mock_situation()
    c = s.cities[0]
    c.currently_building, c.production_turns_left, c.production = "UNIT_SETTLER", 9, 8.0
    b = next(u for u in s.units if "MILITARY" not in u.unit_type)
    b.unit_type, b.build_charges = "UNIT_BUILDER", 3
    s.facts.chops = [ChopTile(c.name, c.x + 1, c.y, "FEATURE_FOREST", 20, True)]
    f = _find(s, f"{c.name}砍 1 格")
    assert f and f[0].plots
    s.facts.chops[0].can_now = False  # 缺科技
    assert not _find(s, "砍 1 格")
    s.facts.chops[0].can_now = True
    c.production = 60.0  # 省不了 2 回合
    assert not _find(s, "砍 1 格")


def test_base_game_without_eras_is_quiet():
    """只有原版：没有时代、忠诚、总督、外交支持。不能报错，也不能乱提醒。"""
    s = mock_situation()
    s.overview.era_dark_threshold = s.overview.era_golden_threshold = s.overview.era_score = 0
    s.governors = s.extras = None
    for c in s.cities:
        c.loyalty, c.loyalty_per_turn = 100, 0
    assert not [f for f in analyze(s) if f.category == "时代" or "总督" in f.title or "忠诚" in f.title]


def test_lite_mode_reads_less():
    class Fake:
        skips, conn, heavy = (), None, {}

        def __init__(self):
            self.calls, self._slow = [], {}

        def __getattr__(self, name):
            async def fn(*a, **k):
                self.calls.append(name)
                if name == "slow":
                    return await a[2]()
                if name == "get_game_overview":
                    return mock_situation().overview
                if name == "get_cities":
                    return (mock_situation().cities,)
                if name == "get_units":
                    return mock_situation().units
                return []
            return fn

    full, lite = Fake(), Fake()
    asyncio.run(g.collect_situation(full))
    sit = asyncio.run(g.collect_situation(lite, lite=True))
    assert sit.cities and sit.extras is None
    heavy = {"get_extras", "get_rival_snapshot", "get_global_settle_scan", "get_district_advisor"}
    assert not heavy & set(lite.calls)
    assert len(lite.calls) < len(full.calls)


# ---------------- Lua 真实执行

lupa = pytest.importorskip("lupa")


def _run(extra_stub: str):
    from test_extras import STUBS, rt

    lua = rt.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(STUBS)
    lua.execute(extra_stub)
    lua.execute(EXTRAS_LUA)
    out = lua.eval("_out")
    return [out[i] for i in range(1, len(out) + 1)]


def test_lua_base_game_still_finishes():
    """原版没有 Game.GetEras / DistrictReplaces 折扣字段：其他数据照样读出来，并正常结束。"""
    lines = _run("")
    assert lines[-1] == SENTINEL
    x = parse_extras(lines, 30)
    assert x.trade_capacity == 2 and x.age == "" and x.districts == []


ERA_STUB = r"""
local function t2(rows, key)
  local t = {}
  for i, r in ipairs(rows) do r.Index = i - 1; t[r[key]] = r; t[i - 1] = r end
  setmetatable(t, {__call = function() local i = 0 return function() i = i + 1 return rows[i] end end})
  return t
end
local M = "COST_PROGRESSION_NUM_UNDER_AVG_PLUS_TECH"
GameInfo.CommemorationTypes = t2({{CommemorationType="COMMEMORATION_INFRASTRUCTURE", CategoryDescription="雄伟壮丽",
  GoldenAgeBonusDescription="a|b", NormalAgeBonusDescription="n"}}, "CommemorationType")
GameInfo.Technologies = t2({{TechnologyType="TECH_WRITING"}, {TechnologyType="TECH_CURRENCY"}}, "TechnologyType")
GameInfo.Civics = t2({{CivicType="CIVIC_X"}}, "CivicType")
GameInfo.Districts = t2({
  {DistrictType="DISTRICT_CAMPUS", PrereqTech="TECH_WRITING", CostProgressionModel=M, CostProgressionParam1=40},
  {DistrictType="DISTRICT_SEOWON", PrereqTech="TECH_WRITING", CostProgressionModel=M, CostProgressionParam1=40, TraitType="T"},
  {DistrictType="DISTRICT_COMMERCIAL_HUB", PrereqTech="TECH_CURRENCY", CostProgressionModel=M, CostProgressionParam1=40},
  {DistrictType="DISTRICT_AQUEDUCT", CostProgressionModel="OTHER"}}, "DistrictType")
GameInfo.DistrictReplaces = t2({{CivUniqueDistrictType="DISTRICT_SEOWON", ReplacesDistrictType="DISTRICT_CAMPUS"}}, "CivUniqueDistrictType")
Game.GetEras = function() return {
  HasHeroicGoldenAge=function() return false end, HasGoldenAge=function() return true end, HasDarkAge=function() return false end,
  GetNextEraCountdown=function() return 6 end, GetPlayerNumAllowedCommemorations=function() return 1 end,
  GetPlayerActiveCommemorations=function() return {} end, GetPlayerCommemorateChoices=function() return {0} end} end
local function dist(t, done) return {GetType=function() return t end, IsComplete=function() return done end} end
Players[0].GetDistricts = function() return {Members=function() return ipairs({dist(1, true), dist(1, false), dist(3, true)}) end} end
Players[0].GetTechs = function() return {HasTech=function(_, i) return i == 0 end} end
Players[0].GetCulture = function() return {HasCivic=function() return false end} end
"""


def test_lua_eras_and_districts():
    x = parse_extras(_run(ERA_STUB), 30)
    assert (x.age, x.era_countdown, x.ded_allowed, x.ded_active) == ("GOLDEN", 7, 1, [])
    assert x.ded_choices[0].name == "雄伟壮丽"
    d = {i.type: i for i in x.districts}
    assert set(d) == {"DISTRICT_CAMPUS", "DISTRICT_COMMERCIAL_HUB"}  # 书院算学院，引水渠不算
    assert (d["DISTRICT_CAMPUS"].placed, d["DISTRICT_CAMPUS"].done, d["DISTRICT_CAMPUS"].unlocked) == (2, 1, True)
    assert not d["DISTRICT_COMMERCIAL_HUB"].unlocked
    assert x.countdown_at(32) == 5


def test_lua_chop_tiles():
    import test_facts_lua as t

    lua = t.rt.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(t.STUBS)
    lua.execute(r"""
local fr = {{FeatureType="FEATURE_FOREST", YieldType="YIELD_PRODUCTION", Yield=20}}
GameInfo.Feature_Removes = function() local i = 0 return function() i = i + 1 return fr[i] end end
GameInfo.Features["FEATURE_FOREST"].RemoveTech = "TECH_MINING"
local get = Map.GetPlot
Map.GetPlot = function(x, y) local q = get(x, y) function q:GetDistrictType() return -1 end return q end
""")
    lua.execute(FACTS_LUA)
    out = lua.eval("_out")
    lines = [out[i] for i in range(1, len(out) + 1)]
    assert lines[-1] == SENTINEL
    from civ6_advisor.facts import parse_facts

    chops = parse_facts(lines).chops
    assert [(c.x, c.y) for c in chops] == [(9, 9), (10, 9), (11, 9)]  # 只算自己领土里的
    assert all(c.can_now and c.base == 20 and c.city == "西安" for c in chops)
