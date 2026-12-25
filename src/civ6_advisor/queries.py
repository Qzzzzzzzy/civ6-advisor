"""每回合都要跑的几条查询，军师自己的版本。

civ6-mcp 自带的查询是给「替玩家操作游戏」的 AI 写的，每回合拿来用有几个问题：
- 科技、威胁、选址三条在游戏核心环境（GameCore）里跑。那是正在算回合的地方，而且问不到「现在忙不忙」；
- 单位和城市的查询会去问地图边缘以外的格子上有没有单位；
- 概况每次把整张地图扫一遍，科技查询对每个科技都把所有单位、建筑、资源表翻一遍，
  选址对每个候选格重复读周围 37 格。

这里全部改在界面环境（InGame）里读，用的都是官方界面自己在用的接口，同样的内容一次只读一遍。
输出格式和 civ6-mcp 一样，继续用它的解析函数。万一某个版本缺接口，game.py 会自动换回它的原版。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from civ_mcp import lua as lq
from civ_mcp.lua._helpers import SENTINEL

_END = f'print("{SENTINEL}")\n'

# 公用开头：我是谁、名字怎么取、看不看得见
_HEAD = r"""
local me = Game.GetLocalPlayer()
local p = Players[me]
local vis = PlayersVisibility[me]
local dip = p:GetDiplomacy()
local te, cu = p:GetTechs(), p:GetCulture()
local function L(s) return (Locale.Lookup(s or ""):gsub("|", "/")) end
-- 这种资源玩家现在看得见吗（战略资源要先研究科技，古物遗址要先推市政）
local function known(res)
  local t = res.PrereqTech and GameInfo.Technologies[res.PrereqTech]
  if t and not te:HasTech(t.Index) then return false end
  local c = res.PrereqCivic and GameInfo.Civics[res.PrereqCivic]
  return c == nil or cu:HasCivic(c.Index)
end
local function foe(pid) return pid == 63 or dip:IsAtWarWith(pid) end
"""

# 看得见的外国单位先列成一张表，后面算距离就行，不用逐格去问地图
_SEEN = r"""
local seen = {}
for pid = 0, 63 do
  local o = Players[pid]
  if pid ~= me and o and o:IsAlive() then
    local war = foe(pid)
    if war or o:IsMajor() then
      for _, e in o:GetUnits():Members() do
        local x, y = e:GetX(), e:GetY()
        if x ~= -9999 and vis:IsVisible(x, y) then
          local info = GameInfo.Units[e:GetType()]
          if info then
            seen[#seen + 1] = {pid = pid, x = x, y = y, u = e, info = info, war = war,
                               hp = e:GetMaxDamage() - e:GetDamage(), max = e:GetMaxDamage()}
          end
        end
      end
    end
  end
end
"""

UNITS_LUA = _HEAD + _SEEN + r"""
for _, u in p:GetUnits():Members() do
  local x, y = u:GetX(), u:GetY()
  if x ~= -9999 then
    local info = GameInfo.Units[u:GetType()]
    local cs, rs = info and info.Combat or 0, info and info.RangedCombat or 0
    local moves = u:GetMovesRemaining()
    local charges = u:GetBuildCharges() or 0
    pcall(function()
      local gp = u:GetGreatPerson()
      if gp and gp:IsGreatPerson() then
        charges = gp:GetActionCharges() or 0
        if charges == 0 then
          local ind = GameInfo.GreatPersonIndividuals[gp:GetIndividual()]
          charges = ind and ind.ActionCharges or 0
        end
      end
    end)
    if charges == 0 then pcall(function() charges = u:GetSpreadCharges() or 0 end) end
    local rel = ""
    pcall(function()
      local r = u:GetReligionType()
      if r and r >= 0 and GameInfo.Religions[r] then rel = GameInfo.Religions[r].ReligionType end
    end)
    -- 够得着的敌人；隔一格以上的远程攻击再问一次游戏有没有被挡住
    local targets = {}
    if moves > 0 and (cs > 0 or rs > 0) then
      local range = rs > 0 and (info.Range or 1) or 1
      for _, e in ipairs(seen) do
        if e.war then
          local d = Map.GetPlotDistance(x, y, e.x, e.y)
          if d >= 1 and d <= range then
            local ok = true
            if d > 1 then
              local at = {}
              at[UnitOperationTypes.PARAM_X] = e.x
              at[UnitOperationTypes.PARAM_Y] = e.y
              ok = UnitManager.CanStartOperation(u, UnitOperationTypes.RANGE_ATTACK, nil, at)
            end
            if ok then targets[#targets + 1] = e.info.UnitType .. "@" .. e.x .. "," .. e.y .. "(" .. e.hp .. "hp)" end
          end
        end
      end
    end
    -- 能不能升级：只问有战斗力的单位，间谍在某些状态下会让这类接口崩溃
    local up, upName, upCost = "0", "", "0"
    if cs > 0 or rs > 0 then
      pcall(function()
        if UnitManager.CanStartCommand(u, UnitCommandTypes.UPGRADE, nil, true) then
          up, upCost = "1", tostring(u:GetUpgradeCost() or 0)
          for _, row in ipairs(info.UpgradeUnitCollection or {}) do
            upName = row.UpgradeUnit or ""
            break
          end
        end
      end)
    end
    local id = u:GetID()
    print(id .. "|" .. (id % 65536) .. "|" .. L(u:GetName()) .. "|" .. (info and info.UnitType or "UNKNOWN") .. "|" .. x .. "," .. y
          .. "|" .. moves .. "/" .. u:GetMaxMoves() .. "|" .. (u:GetMaxDamage() - u:GetDamage()) .. "/" .. u:GetMaxDamage()
          .. "|" .. cs .. "|" .. rs .. "|" .. charges .. "|" .. table.concat(targets, ";") .. "|0|" .. up .. "|" .. upName .. "|" .. upCost
          .. "||" .. rel)
  end
end
""" + _END

CITIES_LUA = _HEAD + _SEEN + r"""
local function typeOf(h)
  if h == nil or h == 0 then return "nothing" end
  local r = GameInfo.Units[h]
  if r then return r.UnitType end
  r = GameInfo.Buildings[h]
  if r then return r.BuildingType end
  r = GameInfo.Districts[h]
  if r then return r.DistrictType end
  r = GameInfo.Projects[h]
  return r and r.ProjectType or "UNKNOWN"
end
local bldgs = {}
for b in GameInfo.Buildings() do bldgs[#bldgs + 1] = {b.Index, b.BuildingType} end
-- 每个城市格子上驻扎的我方战斗单位
local garrison = {}
for _, u in p:GetUnits():Members() do
  local info = u:GetX() ~= -9999 and GameInfo.Units[u:GetType()] or nil
  local fc = info and info.FormationClass
  if fc == "FORMATION_CLASS_LAND_COMBAT" or fc == "FORMATION_CLASS_NAVAL_COMBAT" then
    garrison[u:GetX() .. "," .. u:GetY()] = info.UnitType
  end
end
local list = {}
for _, c in p:GetCities():Members() do
  local id, nm, cx, cy = c:GetID(), L(c:GetName()), c:GetX(), c:GetY()
  list[#list + 1] = {nm, cx, cy}
  local bq, item, left = c:GetBuildQueue(), "nothing", 0
  if bq:GetSize() > 0 then
    item = typeOf(bq:GetCurrentProductionTypeHash())
    if item ~= "nothing" then left = bq:GetTurnsLeft() or 0 end
  end
  local g = c:GetGrowth()
  local need = 0
  pcall(function() need = g:GetAmenitiesNeeded() end)
  -- 区域、城防
  local def, ghp, gmax, whp, wmax = 0, 0, 0, 0, 0
  local dists, pillD = {}, {}
  for _, d in c:GetDistricts():Members() do
    local info = GameInfo.Districts[d:GetType()]
    if info then
      if info.DistrictType == "DISTRICT_CITY_CENTER" then
        pcall(function()
          def = d:GetDefenseStrength() or 0
          gmax = d:GetMaxDamage(DefenseTypes.DISTRICT_GARRISON) or 0
          ghp = gmax - (d:GetDamage(DefenseTypes.DISTRICT_GARRISON) or 0)
          wmax = d:GetMaxDamage(DefenseTypes.DISTRICT_OUTER) or 0
          whp = wmax - (d:GetDamage(DefenseTypes.DISTRICT_OUTER) or 0)
        end)
      else
        dists[#dists + 1] = info.DistrictType .. "@" .. d:GetX() .. "," .. d:GetY()
      end
      if d:IsPillaged() then pillD[#pillD + 1] = info.DistrictType end
    end
  end
  local targets = {}
  if wmax > 0 then
    for _, e in ipairs(seen) do
      if e.war then
        local d = Map.GetPlotDistance(cx, cy, e.x, e.y)
        if d >= 1 and d <= 3 then
          targets[#targets + 1] = e.info.UnitType .. "@" .. e.x .. "," .. e.y .. "(" .. e.hp .. "hp)"
        end
      end
    end
  end
  local has, pillB = {}, {}
  local cb = c:GetBuildings()
  for _, b in ipairs(bldgs) do
    if cb:HasBuilding(b[1]) then
      has[#has + 1] = (b[2]:gsub("BUILDING_", ""))
      if cb:IsPillaged(b[1]) then pillB[#pillB + 1] = b[2] end
    end
  end
  -- 领土里没改良的资源（还没研究出来的资源玩家看不见，不算）、被掠夺的改良设施
  local raw, pillI = {}, {}
  for dy = -3, 3 do for dx = -3, 3 do
    local plot = Map.GetPlot(cx + dx, cy + dy)
    if plot and plot:GetOwner() == me then
      local ri, im = plot:GetResourceType(), plot:GetImprovementType()
      if ri >= 0 and im < 0 then
        local r = GameInfo.Resources[ri]
        if r and known(r) then
          raw[#raw + 1] = r.ResourceType:gsub("RESOURCE_", "") .. "@" .. plot:GetX() .. "," .. plot:GetY()
        end
      elseif im >= 0 then
        pcall(function()
          if plot:IsImprovementPillaged() and GameInfo.Improvements[im] then
            pillI[#pillI + 1] = GameInfo.Improvements[im].ImprovementType:gsub("IMPROVEMENT_", "") .. "@" .. plot:GetX() .. "," .. plot:GetY()
          end
        end)
      end
    end
  end end
  local loy, loyMax, loyPT, flip = 100, 100, 0, 0
  pcall(function()  -- 忠诚度是迭起兴衰才有的
    local ci = c:GetCulturalIdentity()
    loy, loyMax, loyPT, flip = ci:GetLoyalty(), ci:GetMaxLoyalty(), ci:GetLoyaltyPerTurn(), ci:GetTurnsToConversion()
  end)
  print(id .. "|" .. nm .. "|" .. cx .. "," .. cy .. "|" .. c:GetPopulation() .. "|"
        .. string.format("%.1f|%.1f|%.1f|%.1f|%.1f|%.1f", c:GetYield(0), c:GetYield(1), c:GetYield(2), c:GetYield(3), c:GetYield(4), c:GetYield(5))
        .. "|" .. string.format("%.1f", g:GetHousing()) .. "|" .. (need + g:GetAmenities()) .. "|" .. g:GetTurnsUntilGrowth()
        .. "|" .. item .. "|" .. left .. "|" .. def .. "|" .. ghp .. "/" .. gmax .. "|" .. whp .. "/" .. wmax
        .. "|" .. table.concat(targets, ";") .. "|" .. table.concat(pillD, ";") .. "|" .. table.concat(dists, ";")
        .. "|" .. string.format("%.1f|%.1f|%.1f|%d", loy, loyMax, loyPT, flip)
        .. "|" .. string.format("%.1f|%.1f|%d", g:GetFoodSurplus(), g:GetFood(), g:GetGrowthThreshold())
        .. "|" .. table.concat(pillB, ";") .. "|" .. (garrison[cx .. "," .. cy] or ""))
  if #raw > 0 or #pillI > 0 then print("CITYTILES|" .. id .. "|" .. table.concat(raw, ",") .. "|" .. table.concat(pillI, ",")) end
  if #has > 0 then print("CITYBLDG|" .. id .. "|" .. table.concat(has, ",")) end
end
for i = 1, #list do for j = i + 1, #list do
  print("DIST|" .. list[i][1] .. "|" .. list[j][1] .. "|" .. Map.GetPlotDistance(list[i][2], list[i][3], list[j][2], list[j][3]))
end end
""" + _END

THREATS_LUA = _HEAD + _SEEN + r"""
local mine = {}
for _, c in p:GetCities():Members() do mine[#mine + 1] = {c:GetX(), c:GetY()} end
for _, u in p:GetUnits():Members() do
  if u:GetX() ~= -9999 then mine[#mine + 1] = {u:GetX(), u:GetY()} end
end
local names, n = {[63] = "Barbarian"}, 0
for _, e in ipairs(seen) do
  local cs, rs = e.info.Combat or 0, e.info.RangedCombat or 0
  if cs > 0 or rs > 0 then
    if names[e.pid] == nil then
      local cfg = PlayerConfigurations[e.pid]
      names[e.pid] = cfg and L(cfg:GetCivilizationShortDescription()) or ""
    end
    local near = 999
    for _, m in ipairs(mine) do
      local d = Map.GetPlotDistance(m[1], m[2], e.x, e.y)
      if d < near then near = d end
    end
    n = n + 1
    print("THREAT|" .. e.pid .. "|" .. names[e.pid] .. "|" .. e.info.UnitType .. "|" .. e.x .. "," .. e.y .. "|" .. e.hp .. "/" .. e.max
          .. "|CS:" .. cs .. "|RS:" .. rs .. "|dist:" .. near .. "|cs:" .. (Players[e.pid]:IsMajor() and "0" or "1") .. "|uid:" .. e.u:GetID())
  end
end
if n == 0 then print("NO_THREATS") end
""" + _END

TECH_LUA = _HEAD + r"""
local ti, ci = te:GetResearchingTech(), cu:GetProgressingCivic()
local tn, tt, cn, ct = "None", -1, "None", -1
if ti >= 0 then tn, tt = L(GameInfo.Technologies[ti].Name), te:GetTurnsToResearch(ti) end
if ci >= 0 then
  cn = L(GameInfo.Civics[ci].Name)
  if not pcall(function() ct = cu:GetTurnsToProgressCivic(ci) end) then pcall(function() ct = cu:GetTurnsLeftOnCurrentCivic() end) end
end
print("CURRENT|" .. tn .. "|" .. tt .. "|" .. cn .. "|" .. ct)
local era = 0
if not pcall(function() era = Game.GetEras():GetCurrentEra() end) then pcall(function() era = p:GetEra() end) end
local eraOf = {}
for e in GameInfo.Eras() do eraOf[e.EraType] = e.Index end
-- 只记没研究的：能研究的给详情，其余只说缺哪个前置（太靠后的时代不管）
local open, shut, nt, nc = {}, {}, 0, 0
for t in GameInfo.Technologies() do
  if te:HasTech(t.Index) then nt = nt + 1
  elseif t.Index == ti or te:CanResearch(t.Index) then open[t.TechnologyType] = {row = t, unlocks = {}, pre = {}}
  elseif (eraOf[t.EraType] or 99) <= era + 2 then shut[t.TechnologyType] = {row = t, pre = {}} end
end
for r in GameInfo.TechnologyPrereqs() do
  local x = open[r.Technology] or shut[r.Technology]
  if x then x.pre[#x.pre + 1] = r.PrereqTech end
end
local civics, order = {}, {}
for c in GameInfo.Civics() do
  if cu:HasCivic(c.Index) then nc = nc + 1
  elseif (eraOf[c.EraType] or 99) <= era + 2 then
    civics[c.CivicType] = {row = c, pre = {}}
    order[#order + 1] = c.CivicType
  end
end
for r in GameInfo.CivicPrereqs() do
  local x = civics[r.Civic]
  if x then x.pre[#x.pre + 1] = r.PrereqCivic end
end
local boost = {}
for b in GameInfo.Boosts() do
  local k = b.TechnologyType or b.CivicType
  if k and (open[k] or shut[k] or civics[k]) and b.TriggerDescription then boost[k] = L(b.TriggerDescription):gsub("[\r\n]+", " ") end
end
-- 解锁什么：每张表只翻一遍；别的文明的特色单位和建筑不算
local mineTrait = {}
pcall(function()
  local cfg = PlayerConfigurations[me]
  local civ, leader = cfg:GetCivilizationTypeName(), cfg:GetLeaderTypeName()
  for r in GameInfo.CivilizationTraits() do if r.CivilizationType == civ then mineTrait[r.TraitType] = true end end
  for r in GameInfo.LeaderTraits() do if r.LeaderType == leader then mineTrait[r.TraitType] = true end end
end)
local function unlock(rows, pre)
  for r in rows() do
    local x = r.PrereqTech and open[r.PrereqTech]
    if x and (r.TraitType == nil or mineTrait[r.TraitType]) then x.unlocks[#x.unlocks + 1] = pre .. L(r.Name) end
  end
end
pcall(unlock, GameInfo.Units, "")
pcall(unlock, GameInfo.Buildings, "")
pcall(unlock, GameInfo.Districts, "")
pcall(unlock, GameInfo.Improvements, "")
pcall(unlock, GameInfo.Resources, "Reveals ")
pcall(unlock, GameInfo.Projects, "Project: ")
local function pct(a, b) return b > 0 and math.floor(a * 100 / b) or 0 end
for t in GameInfo.Technologies() do
  local x = open[t.TechnologyType]
  if x then
    local cost = te:GetResearchCost(t.Index)
    print("TECH|" .. L(t.Name) .. "|" .. t.TechnologyType .. "|" .. math.floor(cost) .. "|" .. pct(te:GetResearchProgress(t.Index), cost)
          .. "|" .. te:GetTurnsToResearch(t.Index) .. "|" .. (te:HasBoostBeenTriggered(t.Index) and "BOOSTED" or "UNBOOSTED")
          .. "|" .. (boost[t.TechnologyType] or "") .. "|" .. table.concat(x.unlocks, ", ") .. "|" .. table.concat(x.pre, ",") .. "|" .. (t.EraType or ""))
  end
end
print("COMPLETED|" .. nt .. "|" .. nc)
local function missing(x, info, has)
  local out = {}
  for _, k in ipairs(x.pre) do
    local r = info[k]
    if r and not has(r.Index) then out[#out + 1] = L(r.Name) end
  end
  return out
end
local hasC = function(i) return cu:HasCivic(i) end
local hasT = function(i) return te:HasTech(i) end
local late = {}
for _, k in ipairs(order) do
  local x, c = civics[k], civics[k].row
  local lack = missing(x, GameInfo.Civics, hasC)
  local tag = cu:HasBoostBeenTriggered(c.Index) and "BOOSTED" or "UNBOOSTED"
  if #lack == 0 then
    local cost, done, turns = cu:GetCultureCost(c.Index), 0, -1
    pcall(function() done = cu:GetCulturalProgress(c.Index) end)
    local y = cu:GetCultureYield() or 0
    if y > 0 then turns = math.max(1, math.ceil((cost - done) / y)) end
    print("CIVIC|" .. L(c.Name) .. "|" .. k .. "|" .. math.floor(cost) .. "|" .. pct(done, cost) .. "|" .. turns .. "|" .. tag
          .. "|" .. (boost[k] or "") .. "|" .. table.concat(x.pre, ",") .. "|" .. (c.EraType or ""))
  else
    late[#late + 1] = "LOCKED_CIVIC|" .. L(c.Name) .. "|" .. k .. "|" .. table.concat(lack, ",") .. "|" .. (c.EraType or "") .. "|" .. tag .. "|" .. (boost[k] or "")
  end
end
for _, s in ipairs(late) do print(s) end
for k, x in pairs(shut) do
  local lack = missing(x, GameInfo.Technologies, hasT)
  if #lack > 0 then
    print("LOCKED_TECH|" .. L(x.row.Name) .. "|" .. k .. "|" .. table.concat(lack, ",") .. "|" .. (x.row.EraType or "") .. "|"
          .. (te:HasBoostBeenTriggered(x.row.Index) and "BOOSTED" or "UNBOOSTED") .. "|" .. (boost[k] or ""))
  end
end
""" + _END

SETTLE_REACH = 9  # 离自己的城或开拓者多少格以内才考虑

# 能不能建城、有没有淡水直接问游戏：选中开拓者时地图上的绿、蓝、灰、红四种格子就是这个接口给的。
# 打分方法和 civ6-mcp 一样（粮×2 + 锤×2 + 金 + 奢侈×4 + 战略×3 + 水源、地形、忠诚），只是换了读法
SETTLE_LUA = _HEAD + f"local REACH, TOP = {SETTLE_REACH}, 10\n" + r"""
local cities, from, pull = {}, {}, {}
for pid = 0, 62 do
  local o = Players[pid]
  if o and o:IsAlive() then
    local cap = nil
    pcall(function() cap = o:GetCities():GetCapitalCity():GetID() end)
    for _, c in o:GetCities():Members() do
      cities[#cities + 1] = {c:GetX(), c:GetY()}
      if pid == me then from[#from + 1] = {c:GetX(), c:GetY()} end
      if o:IsMajor() then
        pull[#pull + 1] = {c:GetX(), c:GetY(), c:GetPopulation() * (c:GetID() == cap and 1.5 or 1), pid == me}
      end
    end
  end
end
for _, u in p:GetUnits():Members() do
  local info = GameInfo.Units[u:GetType()]
  if u:GetX() ~= -9999 and info and info.FoundCity then from[#from + 1] = {u:GetX(), u:GetY()} end
end
-- 格子编号 → 水源；红色（不能建城）的不在里面
local kind, asked = {}, false
pcall(function()
  local fresh, coast, dry = Map.GetContinentPlotsWaterAvailability()
  for _, i in pairs(dry) do kind[i] = "none" end
  for _, i in pairs(coast) do kind[i] = "coast" end
  for _, i in pairs(fresh) do kind[i] = "fresh" end
  asked = next(kind) ~= nil
end)
local cls = {RESOURCECLASS_STRATEGIC = "S", RESOURCECLASS_LUXURY = "L", RESOURCECLASS_BONUS = "B"}
local cache = {}  -- 每个格子只读一次
local function look(x, y)
  local key = y * 1000 + x
  local t = cache[key]
  if t == nil then
    local plot = Map.GetPlot(x, y)
    if plot == nil or not vis:IsRevealed(plot:GetX(), plot:GetY()) then
      t = false
    else
      t = {f = plot:GetYield(0), p = plot:GetYield(1), g = plot:GetYield(2), plot = plot, i = plot:GetIndex(),
           x = plot:GetX(), y = plot:GetY(), hill = plot:IsHills()}
      local ri = plot:GetResourceType()
      local r = ri >= 0 and GameInfo.Resources[ri] or nil
      if r and known(r) then t.res = (cls[r.ResourceClassType] or "B") .. ":" .. r.ResourceType:gsub("RESOURCE_", "") end
    end
    cache[key] = t
  end
  return t or nil
end
-- 单数行、双数行周围 3 格的偏移和距离，自己算，不用每次都问游戏
local ring = {}
for par = 0, 1 do
  ring[par] = {}
  for ry = -3, 3 do for rx = -3, 3 do
    local y1 = par + ry
    local dq = rx - (y1 - y1 % 2) / 2
    local d = math.max(math.abs(dq), math.abs(ry), math.abs(dq + ry))
    if d <= 3 then ring[par][#ring[par] + 1] = {rx, ry, d} end
  end end
end
local function water(t)
  if asked then return kind[t.i] end
  local fresh, coast = false, false
  pcall(function()  -- 没有上面那个接口时自己判断：河边、湖边、海边
    fresh = t.plot:IsRiver()
    for d = 0, 5 do
      local a = Map.GetAdjacentPlot(t.x, t.y, d)
      if a and a:IsLake() then fresh = true elseif a and a:IsWater() then coast = true end
    end
  end)
  return fresh and "fresh" or coast and "coast" or "none"
end
local extra = {fresh = 5, coast = 3, none = 0}
local out, tried = {}, {}
for _, o in ipairs(from) do
  for dy = -REACH, REACH do for dx = -REACH, REACH do
    local t = look(o[1] + dx, o[2] + dy)
    if t and not tried[t.i] and Map.GetPlotDistance(o[1], o[2], t.x, t.y) <= REACH then
      tried[t.i] = true
      local good = kind[t.i] ~= nil
      if not asked then
        local owner = t.plot:GetOwner()
        good = (owner < 0 or owner == me) and not t.plot:IsWater() and not t.plot:IsMountain() and not t.plot:IsImpassable()
        for _, c in ipairs(cities) do
          if good and Map.GetPlotDistance(t.x, t.y, c[1], c[2]) <= 3 then good = false end
        end
      end
      if good then
        local f, pr, g, res, lux, strat, def = 0, 0, 0, {}, 0, 0, 0
        for _, r in ipairs(ring[t.y % 2]) do
          local n = look(t.x + r[1], t.y + r[2])
          if n then
            f, pr, g = f + n.f, pr + n.p, g + n.g
            if n.res then
              res[#res + 1] = n.res
              local k = n.res:sub(1, 1)
              if k == "L" then lux = lux + 1 elseif k == "S" then strat = strat + 1 end
            end
            if r[3] == 1 and n.hill then def = def + 1 end
          end
        end
        if t.hill then def = def + 2 end
        if t.plot:IsRiver() then def = def + 1 end
        local us, them = 1, 0
        for _, c in ipairs(pull) do
          local d = Map.GetPlotDistance(t.x, t.y, c[1], c[2])
          if d > 0 and d <= 9 then
            local v = c[3] * (10 - d) / 10
            if c[4] then us = us + v else them = them + v end
          end
        end
        local w = water(t)
        local loy = math.max(-20, math.min(20, 10 * (us - them) / (math.min(us, them) + 0.5)))
        local score = f * 2 + pr * 2 + g + lux * 4 + strat * 3 + def + extra[w]
        if loy < 0 then score = score + loy * 2 end
        out[#out + 1] = {t.x, t.y, score, f, pr, w, def, table.concat(res, ","), loy}
      end
    end
  end end
end
table.sort(out, function(a, b) return a[3] > b[3] end)
for i = 1, math.min(TOP, #out) do
  local c = out[i]
  print("SETTLE|" .. c[1] .. "," .. c[2] .. "|" .. string.format("%.1f", c[3]) .. "|" .. math.floor(c[4]) .. "|" .. math.floor(c[5]) .. "|" .. c[6]
        .. "|" .. c[7] .. "|" .. c[8] .. "|" .. string.format("%.1f", c[9]))
end
if #out == 0 then print("NONE") end
""" + _END

# 游戏自带的顾问：生产面板上的推荐图标、科技树上的推荐、选中开拓者和建造者时地图上的推荐格子，都来自这几个接口
HINTS_LUA = _HEAD + r"""
local function typeOf(h)
  local r = GameInfo.Units[h]
  if r then return r.UnitType end
  r = GameInfo.Buildings[h]
  if r then return r.BuildingType end
  r = GameInfo.Districts[h]
  if r then return r.DistrictType end
  r = GameInfo.Projects[h]
  return r and r.ProjectType or nil
end
local ai = nil
pcall(function() ai = p:GetGrandStrategicAI() end)
pcall(function()
  for _, r in pairs(ai:GetTechRecommendations()) do
    local t = GameInfo.Technologies[r.TechHash]
    if t then print("HTECH|" .. t.TechnologyType .. "|" .. (r.TechScore or 0)) end
  end
end)
pcall(function()
  for _, r in pairs(ai:GetCivicsRecommendations()) do
    local t = GameInfo.Civics[r.CivicHash]
    if t then print("HCIVIC|" .. t.CivicType .. "|" .. (r.CivicScore or 0)) end
  end
end)
for _, c in p:GetCities():Members() do
  pcall(function()
    for _, r in pairs(c:GetCityAI():GetBuildRecommendations()) do
      local t = typeOf(r.BuildItemHash)
      if t then print("HBUILD|" .. c:GetID() .. "|" .. t) end
    end
  end)
end
local settler = false
for _, u in p:GetUnits():Members() do
  local info = u:GetX() ~= -9999 and GameInfo.Units[u:GetType()] or nil
  if info and info.FoundCity then settler = true end
  if info and info.UnitType == "UNIT_BUILDER" and u:GetBuildCharges() > 0 then
    pcall(function()
      local c = Cities.GetPlotPurchaseCity(Map.GetPlotIndex(u:GetX(), u:GetY()))
      if c and c:GetOwner() == me then
        for _, r in pairs(c:GetCityAI():GetImprovementRecommendationsForBuilder(u:GetComponentID())) do
          local im, plot = GameInfo.Improvements[r.ImprovementHash], Map.GetPlotByIndex(r.ImprovementLocation)
          if im and plot then print("HIMP|" .. u:GetID() .. "|" .. plot:GetX() .. "|" .. plot:GetY() .. "|" .. im.ImprovementType) end
        end
      end
    end)
  end
end
if settler then
  pcall(function()
    for _, r in pairs(ai:GetSettlementRecommendations()) do
      local plot = Map.GetPlotByIndex(r.SettlingLocation)
      if plot then print("HSETTLE|" .. plot:GetX() .. "|" .. plot:GetY()) end
    end
  end)
end
""" + _END


_EXPLORE = re.compile(r"local pVis = PlayersVisibility\[id\]\nlocal totalPlots.*?print\(\"EXPLORE\|\"[^\n]*\n", re.S)

# 只要比例，隔三格数一格就够准
_EXPLORE_LIGHT = r"""
do
  local pVis = PlayersVisibility[id]
  local rev, land = 0, 0
  for i = 0, Map.GetPlotCount() - 1, 3 do
    local plot = Map.GetPlotByIndex(i)
    if not plot:IsWater() then
      land = land + 1
      if pVis:IsRevealed(i) then rev = rev + 1 end
    end
  end
  print("EXPLORE|" .. rev .. "|" .. land)
end
"""


def overview_query(explore: bool = True) -> str:
    """概况。上游每次都扫一遍整张地图算探索度；探索度变化慢，大部分回合不用算。"""
    lua = lq.build_overview_query()
    out, n = _EXPLORE.subn(lambda _: _EXPLORE_LIGHT if explore else "", lua)
    return out if n == 1 else lua


# 玩家做了什么的「指纹」：每座城在造什么、研究什么、插了哪些卡……变了才需要重读对应的那一项
SYNC_LUA = _HEAD + r"""
local function out(k, f)
  local ok, v = pcall(f)
  print("SYNC|" .. k .. "|" .. (ok and tostring(v) or "?"))
end
out("cities", function()
  local t = {}
  for _, c in p:GetCities():Members() do
    local q = c:GetBuildQueue()
    t[#t + 1] = c:GetID() .. ":" .. (q:GetSize() > 0 and q:GetCurrentProductionTypeHash() or 0)
  end
  return table.concat(t, ",")
end)
out("units", function()
  local n, charges, promo = 0, 0, 0
  for _, u in p:GetUnits():Members() do
    if u:GetX() ~= -9999 then n, charges = n + 1, charges + (u:GetBuildCharges() or 0) end
  end
  return n .. ":" .. charges
end)
out("tech", function() return te:GetResearchingTech() .. ":" .. cu:GetProgressingCivic() end)
out("government", function()
  local t = {cu:GetCurrentGovernment()}
  for i = 0, cu:GetNumPolicySlots() - 1 do t[#t + 1] = cu:GetSlotPolicy(i) end
  return table.concat(t, ":")
end)
out("envoys", function() return p:GetInfluence():GetTokensToGive() end)
out("governors", function()
  local g = p:GetGovernors()
  local t = {g:GetGovernorPoints() - g:GetGovernorPointsSpent()}
  for row in GameInfo.Governors() do
    if g:HasGovernor(row.Hash) then
      local c = g:GetGovernor(row.Hash):GetAssignedCity()
      t[#t + 1] = c and c:GetID() or 0
    end
  end
  return table.concat(t, ":")
end)
out("pantheon", function() return p:GetReligion():GetPantheon() end)
""" + _END


@dataclass
class Hints:
    """游戏自带顾问的推荐，和游戏界面上显示的一样。"""

    techs: list[str] = field(default_factory=list)  # 按分数从高到低
    civics: list[str] = field(default_factory=list)
    builds: dict[int, list[str]] = field(default_factory=dict)  # 城市 → 推荐造的
    improve: dict[int, list[tuple[int, int, str]]] = field(default_factory=dict)  # 建造者 → [(x, y, 设施)]
    settle: list[tuple[int, int]] = field(default_factory=list)


def parse_hints(lines: list[str]) -> Hints:
    h = Hints()
    scored: dict[str, list[tuple[float, str]]] = {"HTECH": [], "HCIVIC": []}
    for ln in lines:
        a = ln.split("|")
        try:
            if a[0] in scored:
                scored[a[0]].append((float(a[2]), a[1]))
            elif a[0] == "HBUILD":
                h.builds.setdefault(int(a[1]), []).append(a[2])
            elif a[0] == "HIMP":
                h.improve.setdefault(int(a[1]), []).append((int(a[2]), int(a[3]), a[4]))
            elif a[0] == "HSETTLE":
                h.settle.append((int(a[1]), int(a[2])))
        except (ValueError, IndexError):
            continue
    h.techs = [t for _, t in sorted(scored["HTECH"], key=lambda x: -x[0])]
    h.civics = [t for _, t in sorted(scored["HCIVIC"], key=lambda x: -x[0])]
    return h


def parse_sync(lines: list[str]) -> dict[str, str]:
    return {a[1]: a[2] for ln in lines if (a := ln.split("|", 2))[0] == "SYNC" and len(a) == 3 and a[2] != "?"}


# 上游的城市查询遇到失效的生产项时会顺手把它从队列里删掉；军师只读，去掉这一句
_QUEUE_WRITE = "pcall(function() bq:RemoveAt(0) end)"
_ASK_PLOT = "Map.GetUnitsAt(tx, ty)"  # 坐标可能在地图外，先确认格子存在


def fallback_cities() -> str:
    lua = lq.build_cities_query().replace(_QUEUE_WRITE, "").replace(_ASK_PLOT, f"Map.GetPlot(tx, ty) and {_ASK_PLOT}")
    if "RemoveAt" in lua:
        raise RuntimeError("civ6-mcp 的城市查询变了，仍包含修改生产队列的语句，已拒绝发送")
    return lua


def fallback_units() -> str:
    """去掉对每个改良设施逐一试探的那两段。

    上游的提交记录写明：反复调用 CanStartOperation 会弄坏引擎状态，结束回合时闪退；军师也用不到那些结果。
    """
    lua = lq.build_units_query().replace(_ASK_PLOT, f"Map.GetPlot(tx, ty) and {_ASK_PLOT}").replace("local lp = {{}}", "local lp = {}")
    for unit in ("UNIT_BUILDER", "UNIT_MILITARY_ENGINEER"):
        lua = lua.replace(f'if ut == "{unit}" and u:GetMovesRemaining() > 0 then', "if false then")
    return lua
