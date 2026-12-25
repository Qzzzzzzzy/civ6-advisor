-- 一局假的文明6：够真实，能让军师的每一条查询都真的跑一遍。
--
-- 只提供确认存在的接口（官方界面代码或 civ6-mcp 里用到的）。调用不存在的接口会报错，和真游戏一样，
-- 这样写错接口名测试就会失败。每次接口调用都计数，用来比较查询的轻重。
-- 全局表 CFG 由 Python 传进来：mode（ruleset）、missing（哪些接口在界面环境里没有）、names（类型名 → 中文名）。

COUNT = {calls = 0, rows = 0, writes = 0}
CTX = "InGame"
local BY = {}
COUNT.by = BY

local function hit(k)
  COUNT.calls = COUNT.calls + 1
  BY[k] = (BY[k] or 0) + 1
end

local function gone(k) return CFG.missing[k] or CFG.missing[CTX .. "." .. k] end

-- 对象：方法不存在就是 nil
local function mk(kind, methods)
  return setmetatable({_kind = kind}, {__index = function(_, k)
    local f = methods[k]
    if f == nil or gone(kind .. "." .. k) then return nil end
    return function(...) hit(kind .. "." .. k) return f(...) end
  end})
end

local function static(kind, methods)
  return setmetatable({}, {__index = function(_, k)
    local f = methods[k]
    if f == nil or gone(kind .. "." .. k) then return nil end
    if type(f) ~= "function" then return f end
    return function(...) hit(kind .. "." .. k) return f(...) end
  end})
end

local function members(list) return function() return ipairs(list) end end

-- ------------------------------------------------------------------ 数据表

local hashOf, nextHash = {}, -700000
local GI = {}
local function tableOf(name, key, rows)
  local byKey, byHash = {}, {}
  for i, r in ipairs(rows) do
    r.Index = i - 1
    if key and r[key] then
      nextHash = nextHash + 7919
      r.Hash = nextHash
      hashOf[r[key]] = r.Hash
      byKey[r[key]], byHash[r.Hash] = r, r
      if r.Name == nil then r.Name = CFG.names[r[key]] or r[key] end
    end
  end
  GI[name] = setmetatable({}, {
    __call = function()
      hit("GameInfo." .. name .. "()")
      local i = 0
      return function()
        i = i + 1
        if rows[i] then COUNT.rows = COUNT.rows + 1 end
        return rows[i]
      end
    end,
    __index = function(_, k)
      if type(k) == "number" then return (k >= 0 and k < #rows) and rows[k + 1] or byHash[k] end
      return byKey[k]
    end})
  return rows
end

local XP1 = CFG.mode ~= "standard"
local XP2 = CFG.mode == "gathering_storm"

local ERAS = {"ANCIENT", "CLASSICAL", "MEDIEVAL", "RENAISSANCE", "INDUSTRIAL", "MODERN", "ATOMIC", "INFORMATION"}
local rows = {}
for _, e in ipairs(ERAS) do rows[#rows + 1] = {EraType = "ERA_" .. e, Name = CFG.names["ERA_" .. e] or e} end
tableOf("Eras", "EraType", rows)

-- 科技：每个时代 9 个，每个依赖上一层的两个
local function tree(kind, list)
  local out, pre = {}, {}
  for i, t in ipairs(list) do
    local era = ERAS[math.min(#ERAS, math.floor((i - 1) / 9) + 1)]
    out[#out + 1] = {[kind] = t, EraType = "ERA_" .. era, Cost = 25 + (i - 1) * 30, Description = "LOC_" .. t .. "_DESC"}
    if i > 4 then
      pre[#pre + 1] = {i, i - 4}
      if i % 2 == 0 then pre[#pre + 1] = {i, i - 3} end
    end
  end
  return out, pre
end
local techs, tpre = tree("TechnologyType", CFG.techs)
tableOf("Technologies", "TechnologyType", techs)
rows = {}
for _, x in ipairs(tpre) do rows[#rows + 1] = {Technology = techs[x[1]].TechnologyType, PrereqTech = techs[x[2]].TechnologyType} end
local techPre = tableOf("TechnologyPrereqs", nil, rows)
local civics, cpre = tree("CivicType", CFG.civics)
tableOf("Civics", "CivicType", civics)
rows = {}
for _, x in ipairs(cpre) do rows[#rows + 1] = {Civic = civics[x[1]].CivicType, PrereqCivic = civics[x[2]].CivicType} end
local civicPre = tableOf("CivicPrereqs", nil, rows)
rows = {}
for i, t in ipairs(techs) do rows[#rows + 1] = {BoostID = i, TechnologyType = t.TechnologyType, TriggerDescription = "尤里卡条件" .. i} end
for i, c in ipairs(civics) do rows[#rows + 1] = {BoostID = 200 + i, CivicType = c.CivicType, TriggerDescription = "鼓舞条件" .. i} end
tableOf("Boosts", nil, rows)

local function techAt(i) return techs[(i - 1) % #techs + 1].TechnologyType end

rows = {}
for i, u in ipairs(CFG.units) do
  local t = u[1]
  rows[#rows + 1] = {
    UnitType = t, Combat = u[2], RangedCombat = u[3], Range = u[4], Cost = u[5], PrereqTech = u[6] or nil, Maintenance = 1,
    TraitType = u[7] or nil, FormationClass = u[2] > 0 and "FORMATION_CLASS_LAND_COMBAT" or "FORMATION_CLASS_CIVILIAN",
    FoundCity = t == "UNIT_SETTLER", MakeTradeRoute = t == "UNIT_TRADER", BaseMoves = 2, Domain = "DOMAIN_LAND",
    PromotionClass = "PROMOTION_CLASS_MELEE", UpgradeUnitCollection = u[8] and {{UpgradeUnit = u[8]}} or {},
    Description = "LOC_" .. t .. "_DESC", CanTrain = true}
end
tableOf("Units", "UnitType", rows)
rows = {}
for i, b in ipairs(CFG.buildings) do
  rows[#rows + 1] = {BuildingType = b[1], Cost = b[2], PrereqTech = b[3] or nil, PrereqDistrict = b[4] or nil, IsWonder = b[5] or false,
                     TraitType = b[6] or nil, Maintenance = 1, Housing = 0, Entertainment = 0, Description = "LOC_" .. b[1] .. "_DESC"}
end
tableOf("Buildings", "BuildingType", rows)
rows = {}
for _, d in ipairs(CFG.districts) do
  rows[#rows + 1] = {DistrictType = d[1], Cost = 54, PrereqTech = d[2] or nil, PrereqCivic = d[3] or nil, RequiresPopulation = d[4] or false,
                     OnePerCity = true, Housing = 0, Entertainment = 0, Description = "LOC_" .. d[1] .. "_DESC"}
end
tableOf("Districts", "DistrictType", rows)
rows = {}
for i = 1, 60 do rows[#rows + 1] = {ProjectType = "PROJECT_SIM_" .. i, Cost = 100, Description = "LOC_PROJECT"} end
rows[1].ProjectType = "PROJECT_ENHANCE_DISTRICT_CAMPUS"
rows[1].PrereqDistrict = "DISTRICT_CAMPUS"
for i, x in ipairs({{"PROJECT_LAUNCH_EARTH_SATELLITE", "TECH_ROCKETRY", 900}, {"PROJECT_LAUNCH_MOON_LANDING", "TECH_SATELLITES", 1500},
                    {"PROJECT_LAUNCH_MARS_BASE", "TECH_NANOTECHNOLOGY", 1800}, {"PROJECT_LAUNCH_EXOPLANET_EXPEDITION", "TECH_SMART_MATERIALS", 2100},
                    {"PROJECT_TERRESTRIAL_LASER", "TECH_OFFWORLD_MISSION", 600}}) do
  rows[i + 1] = {ProjectType = x[1], PrereqTech = x[2], Cost = x[3], PrereqDistrict = "DISTRICT_SPACEPORT", Description = "LOC_PROJECT"}
end
tableOf("Projects", "ProjectType", rows)

rows = {}
for _, r in ipairs(CFG.resources) do
  rows[#rows + 1] = {ResourceType = r[1], ResourceClassType = "RESOURCECLASS_" .. r[2], PrereqTech = r[3] or nil, PrereqCivic = r[4] or nil}
end
tableOf("Resources", "ResourceType", rows)
rows = {}
for _, t in ipairs({"FARM", "MINE", "QUARRY", "PASTURE", "CAMP", "PLANTATION", "FISHING_BOATS", "OIL_WELL", "OFFSHORE_OIL_RIG", "LUMBER_MILL", "FORT"}) do
  rows[#rows + 1] = {ImprovementType = "IMPROVEMENT_" .. t, Buildable = true, PrereqTech = t == "MINE" and "TECH_MINING" or nil, Housing = 0,
                     Description = "LOC_" .. t}
end
tableOf("Improvements", "ImprovementType", rows)
tableOf("Terrains", "TerrainType", {{TerrainType = "TERRAIN_GRASS"}, {TerrainType = "TERRAIN_PLAINS"}, {TerrainType = "TERRAIN_DESERT"},
                                    {TerrainType = "TERRAIN_COAST"}, {TerrainType = "TERRAIN_OCEAN"}, {TerrainType = "TERRAIN_GRASS_MOUNTAIN"}})
tableOf("Features", "FeatureType", {{FeatureType = "FEATURE_FOREST", RemoveTech = "TECH_MINING"}, {FeatureType = "FEATURE_JUNGLE", RemoveTech = "TECH_BRONZE_WORKING"},
                                    {FeatureType = "FEATURE_REEF"}, {FeatureType = "FEATURE_GEOTHERMAL_FISSURE"}})
tableOf("Yields", "YieldType", {{YieldType = "YIELD_FOOD"}, {YieldType = "YIELD_PRODUCTION"}, {YieldType = "YIELD_GOLD"},
                                {YieldType = "YIELD_SCIENCE"}, {YieldType = "YIELD_CULTURE"}, {YieldType = "YIELD_FAITH"}})
tableOf("Governments", "GovernmentType", {{GovernmentType = "GOVERNMENT_CHIEFDOM", Name = "酋邦", Tier = "Tier0"},
                                          {GovernmentType = "GOVERNMENT_CLASSICAL_REPUBLIC", Name = "古典共和", Tier = "Tier1", PrereqCivic = "CIVIC_POLITICAL_PHILOSOPHY"}})
rows = {}
for i, x in ipairs(CFG.policies) do
  rows[#rows + 1] = {PolicyType = x[1], GovernmentSlotType = x[2], Description = "效果" .. i, PrereqCivic = x[3] or nil}
end
tableOf("Policies", "PolicyType", rows)
tableOf("Religions", "ReligionType", {{ReligionType = "RELIGION_BUDDHISM", Name = "佛教"}, {ReligionType = "RELIGION_TAOISM", Name = "道教"}})
rows = {}
for i = 1, 25 do rows[#rows + 1] = {BeliefType = "BELIEF_PANTHEON_" .. i, Name = "信仰" .. i, Description = "说明" .. i, BeliefClassType = "BELIEF_CLASS_PANTHEON"} end
rows[1].BeliefType = "BELIEF_DIVINE_SPARK"
for i = 1, 40 do rows[#rows + 1] = {BeliefType = "BELIEF_OTHER_" .. i, Name = "教义" .. i, Description = "说明", BeliefClassType = "BELIEF_CLASS_FOLLOWER"} end
tableOf("Beliefs", "BeliefType", rows)
tableOf("GreatPersonClasses", "GreatPersonClassType", {{GreatPersonClassType = "GREAT_PERSON_CLASS_SCIENTIST"}, {GreatPersonClassType = "GREAT_PERSON_CLASS_ENGINEER"}})
tableOf("GreatPersonIndividuals", "GreatPersonIndividualType", {{GreatPersonIndividualType = "GREAT_PERSON_INDIVIDUAL_HYPATIA", Name = "希帕提娅", ActionCharges = 1},
                                                               {GreatPersonIndividualType = "GREAT_PERSON_INDIVIDUAL_BI_SHENG", Name = "毕昇", ActionCharges = 1}})
tableOf("Agendas", "AgendaType", {{AgendaType = "AGENDA_A", Name = "议程甲", Description = "喜欢强军"}, {AgendaType = "AGENDA_B", Name = "议程乙", Description = "喜欢奇观"}})
tableOf("HistoricalAgendas", nil, {{LeaderType = "LEADER_CIV1", AgendaType = "AGENDA_A"}})
tableOf("Victories", "VictoryType", {{VictoryType = "VICTORY_TECHNOLOGY"}, {VictoryType = "VICTORY_CULTURE"}, {VictoryType = "VICTORY_CONQUEST"},
                                     {VictoryType = "VICTORY_RELIGIOUS"}, XP2 and {VictoryType = "VICTORY_DIPLOMATIC"} or nil})
tableOf("Difficulties", "DifficultyType", {{DifficultyType = "DIFFICULTY_PRINCE", Name = "王子"}, {DifficultyType = "DIFFICULTY_KING", Name = "国王"}})
tableOf("GameSpeeds", "GameSpeedType", {{GameSpeedType = "GAMESPEED_STANDARD", Name = "标准", CostMultiplier = 100}})
tableOf("Leaders", "LeaderType", {{LeaderType = "LEADER_QIN", Name = "秦始皇", InheritFrom = "LEADER_DEFAULT"},
                                  {LeaderType = "LEADER_CIV1", Name = "领袖一", InheritFrom = "LEADER_DEFAULT"},
                                  {LeaderType = "LEADER_CS", Name = "城邦", InheritFrom = "LEADER_MINOR_CIV_SCIENTIFIC"}})
tableOf("Civilizations", "CivilizationType", {{CivilizationType = "CIVILIZATION_CHINA", Name = "中国", Description = "中华帝国", StartingCivilizationLevelType = "CIVILIZATION_LEVEL_FULL_CIV"},
                                              {CivilizationType = "CIVILIZATION_CIV1", Name = "文明一", Description = "", StartingCivilizationLevelType = "CIVILIZATION_LEVEL_FULL_CIV"}})
tableOf("CivilizationLeaders", nil, {{CivilizationType = "CIVILIZATION_CHINA", LeaderType = "LEADER_QIN"}})
tableOf("CivilizationTraits", nil, {{CivilizationType = "CIVILIZATION_CHINA", TraitType = "TRAIT_CIVILIZATION_DYNASTIC_CYCLE"}})
tableOf("LeaderTraits", nil, {{LeaderType = "LEADER_QIN", TraitType = "FIRST_EMPEROR_TRAIT"}})
tableOf("Traits", "TraitType", {{TraitType = "TRAIT_CIVILIZATION_DYNASTIC_CYCLE", Name = "朝代更替", Description = "尤里卡和鼓舞更强"},
                                {TraitType = "FIRST_EMPEROR_TRAIT", Name = "始皇帝", Description = "建造者能加速奇观"}})
tableOf("UnitReplaces", nil, {})
tableOf("BuildingReplaces", nil, {})
tableOf("DistrictReplaces", nil, {})
tableOf("Building_YieldChanges", nil, {{BuildingType = "BUILDING_LIBRARY", YieldType = "YIELD_SCIENCE", YieldChange = 2}})
tableOf("District_Adjacencies", nil, {{DistrictType = "DISTRICT_CAMPUS", YieldChangeId = "Mountains_Science"}})
tableOf("Adjacency_YieldChanges", "ID", {{ID = "Mountains_Science", Description = "旁边每座山 +1"}})
tableOf("ObsoletePolicies", nil, {})
tableOf("Government_SlotCounts", nil, {{GovernmentType = "GOVERNMENT_CHIEFDOM", GovernmentSlotType = "SLOT_ECONOMIC", NumSlots = 1}})
tableOf("UnitOperations", "OperationType", {{OperationType = "UNITOPERATION_BUILD_ROUTE"}})
-- 遍历这张表会让真游戏崩溃，这里碰一下就报错
GI.Improvement_ValidResources = setmetatable({}, {__call = function() error("CRASH: EXCEPTION_ACCESS_VIOLATION") end})
if XP1 then
  tableOf("Governors", "GovernorType", {
    {GovernorType = "GOVERNOR_THE_EDUCATOR", Name = "平加拉", Title = "教育家", Description = "科技文化", TransitionStrength = 100},
    {GovernorType = "GOVERNOR_THE_BUILDER", Name = "梁", Title = "测量师", Description = "建造者", TransitionStrength = 100}})
  tableOf("GovernorPromotions", "GovernorPromotionType", {
    {GovernorPromotionType = "GOVERNOR_PROMOTION_EDUCATOR_LIBRARIAN", Name = "图书管理员", Description = "+15%", Level = 0, Column = 1},
    {GovernorPromotionType = "GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER", Name = "研究员", Description = "每人口 +1", Level = 1, Column = 0},
    {GovernorPromotionType = "GOVERNOR_PROMOTION_EDUCATOR_GRANTS", Name = "拨款", Description = "伟人翻倍", Level = 2, Column = 1},
    {GovernorPromotionType = "GOVERNOR_PROMOTION_BUILDER_GUILDMASTER", Name = "行会会长", Description = "多一次", Level = 0, Column = 1}})
  tableOf("GovernorPromotionSets", nil, {
    {GovernorType = "GOVERNOR_THE_EDUCATOR", GovernorPromotion = "GOVERNOR_PROMOTION_EDUCATOR_LIBRARIAN"},
    {GovernorType = "GOVERNOR_THE_EDUCATOR", GovernorPromotion = "GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER"},
    {GovernorType = "GOVERNOR_THE_EDUCATOR", GovernorPromotion = "GOVERNOR_PROMOTION_EDUCATOR_GRANTS"},
    {GovernorType = "GOVERNOR_THE_BUILDER", GovernorPromotion = "GOVERNOR_PROMOTION_BUILDER_GUILDMASTER"}})
  tableOf("GovernorPromotionPrereqs", nil, {
    {GovernorPromotionType = "GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER", PrereqGovernorPromotion = "GOVERNOR_PROMOTION_EDUCATOR_LIBRARIAN"},
    {GovernorPromotionType = "GOVERNOR_PROMOTION_EDUCATOR_GRANTS", PrereqGovernorPromotion = "GOVERNOR_PROMOTION_EDUCATOR_RESEARCHER"}})
  tableOf("CommemorationTypes", "CommemorationType", {
    {CommemorationType = "COMMEMORATION_INFRASTRUCTURE", CategoryDescription = "雄伟壮丽", GoldenAgeBonusDescription = "黄金", NormalAgeBonusDescription = "普通"}})
  tableOf("Policies_XP1", nil, {})
end
GameInfo = GI

-- ------------------------------------------------------------------ 地图：84×54，左右相连

local W, H = CFG.width, CFG.height
local plots, seed = {}, 12345
local function rnd(n) seed = (seed * 1103515245 + 12345) % 2147483648 return math.floor(seed / 65536) % n end
local function odd(y) return y % 2 end
local function dist(x1, y1, x2, y2)
  local function d(ax)
    local q1, q2 = ax - (y1 - odd(y1)) / 2, x2 - (y2 - odd(y2)) / 2
    local dq, dr = q2 - q1, y2 - y1
    return math.max(math.abs(dq), math.abs(dr), math.abs(dq + dr))
  end
  return math.min(d(x1), d(x1 + W), d(x1 - W))
end
local function rowOf(tab, key, val) return GI[tab][val].Index end
for y = 0, H - 1 do for x = 0, W - 1 do
  local edge = y < 3 or y > H - 4
  local water = edge or (x % 28 > 20) or rnd(100) < 6
  local d = {x = x, y = y, water = water, mountain = not water and rnd(100) < 5, hill = not water and rnd(100) < 25,
             river = not water and rnd(100) < 22, owner = -1, res = -1, imp = -1, feat = -1, dist = -1,
             terrain = water and 3 or rnd(3), city = nil}
  if d.mountain then d.terrain, d.hill = 5, false end
  if not d.mountain and rnd(100) < 9 then d.res = rnd(#CFG.resources) end
  if not water and not d.mountain and rnd(100) < 20 then d.feat = rnd(2) end
  plots[#plots + 1] = d
end end
local function P(x, y)
  if y < 0 or y >= H then return nil end
  return plots[y * W + (x % W) + 1]
end
SIM = {plots = plots, P = P, dist = dist}

local plotObj = {}
local function around(x, y)
  local o = odd(y)
  return {{x + o, y + 1}, {x + 1, y}, {x + o, y - 1}, {x + o - 1, y - 1}, {x - 1, y}, {x + o - 1, y + 1}}
end
local function plotOf(d)
  if d == nil then return nil end
  local i = d.y * W + d.x
  if plotObj[i] then return plotObj[i] end
  local function yieldAt(_, k)
    if d.water then return ({1, 0, 1})[k + 1] or 0 end
    if d.mountain then return 0 end
    return ({2, d.hill and 1 or 0, 0})[k + 1] or 0
  end
  local function nearWater()
    for _, a in ipairs(around(d.x, d.y)) do local p = P(a[1], a[2]) if p and p.water then return true end end
    return false
  end
  plotObj[i] = mk("Plot", {
    GetIndex = function() return i end, GetX = function() return d.x end, GetY = function() return d.y end,
    IsWater = function() return d.water end, IsLake = function() return false end, IsHills = function() return d.hill end,
    IsMountain = function() return d.mountain end, IsImpassable = function() return d.mountain end,
    IsRiver = function() return d.river end, IsCoastalLand = function() return not d.water and nearWater() end,
    IsFreshWater = function() return d.river end, GetOwner = function() return d.owner end,
    GetResourceType = function() return d.res end, GetImprovementType = function() return d.imp end,
    GetFeatureType = function() return d.feat end, GetTerrainType = function() return d.terrain end,
    GetDistrictType = function() return d.dist end, GetWonderType = function() return -1 end,
    GetYield = yieldAt, GetAppeal = function() return 2 end, IsImprovementPillaged = function() return d.pillaged or false end})
  return plotObj[i]
end
local unitsAt
Map = static("Map", {
  GetGridSize = function() return W, H end, GetPlotCount = function() return W * H end, IsWrapX = function() return true end,
  GetPlotByIndex = function(i) return plotOf(plots[i + 1]) end,
  GetPlot = function(x, y) return plotOf(P(x, y)) end,
  GetPlotIndex = function(x, y) return y * W + (x % W) end,
  GetPlotDistance = function(a, b, c, d) if d == nil then error("GetPlotDistance 要四个坐标") end return dist(a, b, c, d) end,
  GetAdjacentPlot = function(x, y, k) local a = around(x, y)[k + 1] return plotOf(P(a[1], a[2])) end,
  GetUnitsAt = function(x, y)
    if y < 0 or y >= H then error("CRASH: 问了地图外的格子 " .. x .. "," .. y) end
    return unitsAt(x % W, y)
  end,
  GetContinentPlotsWaterAvailability = function() return SIM.water() end,
})

-- ------------------------------------------------------------------ 玩家、城市、单位

local players, cities, units = {}, {}, {}
SIM.players, SIM.cities, SIM.units = players, cities, units
TURN, ACTIVE, BUSY, MSGS, SEED = 60, true, false, false, 4242

local function cityObj(c)
  local growth = mk("Growth", {
    GetAmenities = function() return c.amen end, GetAmenitiesNeeded = function() return c.need end,
    GetHousing = function() return c.housing end, GetTurnsUntilGrowth = function() return 6 end,
    GetFoodSurplus = function() return 3.0 end, GetFood = function() return 5.0 end, GetGrowthThreshold = function() return 20 end})
  local queue = mk("BuildQueue", {
    GetSize = function() return c.item and 1 or 0 end,
    GetCurrentProductionTypeHash = function() return c.item and hashOf[c.item] or 0 end,
    GetTurnsLeft = function(_, h) return h and SIM.turns(c, h) or (c.item and 5 or -1) end,
    CanProduce = function(_, h) return SIM.canProduce(c, h) end,
    GetProductionCost = function(_, h) return SIM.cost(h) end,
    GetProjectCost = function(_, i) return GI.Projects[i].Cost end,
    GetProjectProgress = function(_, i) return (c.projects or {})[GI.Projects[i].ProjectType] or 0 end,
    RemoveAt = function() COUNT.writes = COUNT.writes + 1 end})
  local dobjs = {}
  for _, d in ipairs(c.districts) do
    local row = GI.Districts[d[1]]
    dobjs[#dobjs + 1] = mk("District", {
      GetType = function() return row.Index end, GetX = function() return d[2] end, GetY = function() return d[3] end,
      IsComplete = function() return true end, IsPillaged = function() return d.pillaged or false end,
      GetDefenseStrength = function() return 20 end,
      GetMaxDamage = function(_, t) return t == DefenseTypes.DISTRICT_OUTER and (c.walls and 100 or 0) or 200 end,
      GetDamage = function() return 0 end})
  end
  local bobj = mk("Buildings", {HasBuilding = function(_, i) return c.has[GI.Buildings[i].BuildingType] or false end,
                                IsPillaged = function() return false end})
  local o
  o = mk("City", {
    GetID = function() return c.id end, GetOwner = function() return c.owner end, GetName = function() return c.name end,
    GetX = function() return c.x end, GetY = function() return c.y end, GetPopulation = function() return c.pop end,
    IsCapital = function() return c.cap end, IsOriginalCapital = function() return c.cap end,
    GetYield = function(_, i) return ({10.0, c.prod, 6.0, 5.0, 3.0, 1.0})[i + 1] end,
    GetGrowth = function() return growth end, GetBuildQueue = function() return queue end,
    GetDistricts = function() return mk("Districts", {Members = members(dobjs)}) end,
    GetBuildings = function() return bobj end, GetStrengthValue = function() return 20 end,
    GetCulturalIdentity = XP1 and function() return mk("Identity", {
      GetLoyalty = function() return 100 end, GetMaxLoyalty = function() return 100 end,
      GetLoyaltyPerTurn = function() return 2.0 end, GetTurnsToConversion = function() return 0 end}) end or nil,
    GetGold = function() return mk("CityGold", {GetPurchaseCost = function(_, _, h) return SIM.cost(h) * 4 end}) end,
    GetTrade = function() return mk("CityTrade", {GetOutgoingRoutes = function() return c.routes or {} end}) end,
    GetReligion = function() return mk("CityReligion", {GetMajorityReligion = function() return -1 end}) end,
    GetCityAI = function() return mk("CityAI", {
      GetBuildRecommendations = function() return {{BuildItemHash = hashOf.BUILDING_MONUMENT, BuildItemScore = 5}, {BuildItemHash = hashOf.UNIT_SETTLER, BuildItemScore = 3}} end,
      GetImprovementRecommendationsForBuilder = function(_, uid)
        if uid == nil then error("要传单位的 ComponentID") end
        return {{ImprovementLocation = c.y * W + (c.x + 1) % W, ImprovementHash = hashOf.IMPROVEMENT_FARM}}
      end}) end})
  c.obj = o
  return o
end

function SIM.addCity(owner, x, y, name, opt)
  opt = opt or {}
  local n = 0
  for _, c in ipairs(cities) do if c.owner == owner then n = n + 1 end end
  local c = {owner = owner, x = x, y = y, name = name, id = (n + 1) * 65536 + n + owner * 0, cap = n == 0, pop = opt.pop or 5,
             prod = opt.prod or 10.0, amen = 2, need = 1, housing = 8.0, item = opt.item, has = {}, walls = opt.walls,
             districts = {{"DISTRICT_CITY_CENTER", x, y}}}
  for _, b in ipairs(opt.has or {}) do c.has["BUILDING_" .. b] = true end
  if c.cap then c.has.BUILDING_PALACE = true end
  for _, d in ipairs(opt.districts or {}) do
    c.districts[#c.districts + 1] = {"DISTRICT_" .. d[1], x + d[2], y + d[3]}
    P(x + d[2], y + d[3]).dist = GI.Districts["DISTRICT_" .. d[1]].Index
  end
  for _, p in ipairs(plots) do if p.owner < 0 and dist(x, y, p.x, p.y) <= 3 then p.owner, p.city = owner, c end end
  local me = P(x, y)
  me.water, me.mountain, me.dist = false, false, GI.Districts["DISTRICT_CITY_CENTER"].Index
  cities[#cities + 1] = c
  cityObj(c)
  return c
end

local uid = 0
function SIM.addUnit(owner, t, x, y, opt)
  opt = opt or {}
  uid = uid + 1
  local row = GI.Units[t]
  local u = {owner = owner, type = t, x = x, y = y, id = uid * 65536 + uid, moves = opt.moves or 2, damage = opt.damage or 0,
             charges = t == "UNIT_BUILDER" and (opt.charges or 3) or 0, promo = opt.promo}
  local gp = mk("GreatPerson", {IsGreatPerson = function() return opt.gp ~= nil end, GetActionCharges = function() return 0 end,
                                GetIndividual = function() return opt.gp or -1 end})
  u.obj = mk("Unit", {
    GetID = function() return u.id end, GetOwner = function() return u.owner end, GetType = function() return row.Index end,
    GetName = function() return row.Name end, GetX = function() return u.x end, GetY = function() return u.y end,
    GetMovesRemaining = function() return u.moves end, GetMaxMoves = function() return 2 end,
    GetMaxDamage = function() return 100 end, GetDamage = function() return u.damage end,
    GetBuildCharges = function() return u.charges end, GetSpreadCharges = function() return 0 end,
    GetReligionType = function() return -1 end, GetGreatPerson = function() return gp end,
    GetUpgradeCost = function() return 110 end, GetComponentID = function() return {player = u.owner, id = u.id, type = 1} end})
  units[#units + 1] = u
  return u
end
function SIM.kill(u) for i, x in ipairs(units) do if x == u then table.remove(units, i) return end end end

unitsAt = function(x, y)
  local list = {}
  for _, u in ipairs(units) do if u.x == x and u.y == y then list[#list + 1] = u.obj end end
  if #list == 0 then return nil end
  return mk("PlotUnits", {Units = function() local i = 0 return function() i = i + 1 return list[i] end end})
end

local function hasTech(p, t) return p.techs[t] or false end
local function playerObj(p)
  local function mine(list) local out = {} for _, c in ipairs(list) do if c.owner == p.id then out[#out + 1] = c.obj end end return out end
  local techsObj = mk("Techs", {
    GetResearchingTech = function() return p.research and GI.Technologies[p.research].Index or -1 end,
    HasTech = function(_, i) return hasTech(p, techs[i + 1].TechnologyType) end,
    CanResearch = function(_, i)
      local t = techs[i + 1].TechnologyType
      if hasTech(p, t) then return false end
      for _, r in ipairs(techPre) do if r.Technology == t and not hasTech(p, r.PrereqTech) then return false end end
      return true
    end,
    GetResearchCost = function(_, i) return techs[i + 1].Cost end, GetResearchProgress = function(_, i) return techs[i + 1].Cost * 0.4 end,
    GetTurnsToResearch = function() return 5 end, HasBoostBeenTriggered = function(_, i) return i % 3 == 0 end,
    GetScienceYield = function() return 20.0 end})
  local cultureObj = mk("Culture", {
    GetProgressingCivic = function() return p.civic and GI.Civics[p.civic].Index or -1 end,
    HasCivic = function(_, i) return p.civics[civics[i + 1].CivicType] or false end,
    CanProgress = function() return true end, GetCultureCost = function(_, i) return civics[i + 1].Cost end,
    GetCulturalProgress = function(_, i) return civics[i + 1].Cost * 0.25 end, GetTurnsToProgressCivic = function() return 4 end, GetTurnsLeftOnCurrentCivic = function() return 4 end,
    HasBoostBeenTriggered = function(_, i) return i % 2 == 0 end, GetCultureYield = function() return 12.0 end,
    GetCurrentGovernment = function() return p.gov or -1 end, GetNumPolicySlots = function() return #p.slots end,
    GetSlotType = function(_, i) return p.slots[i + 1][1] end, GetSlotPolicy = function(_, i) return p.slots[i + 1][2] end,
    IsPolicyUnlocked = function(_, i) return i < 9 end, CanSlotPolicy = function() return true end,
    GetStaycationers = function() return 5 end, GetTouristsTo = function() return 1 end, GetTouristsFrom = function() return 1 end})
  local govs = XP1 and mk("Governors", {
    GetGovernorPoints = function() return p.govPoints end, GetGovernorPointsSpent = function() return 1 end,
    CanAppoint = function() return p.govPoints > 1 end,
    HasGovernor = function(_, h) return h == hashOf.GOVERNOR_THE_EDUCATOR end,
    GetGovernor = function() return mk("Governor", {
      GetAssignedCity = function() return mine(cities)[1] end, IsEstablished = function() return true end,
      GetTurnsToEstablish = function() return 0 end,
      HasPromotion = function(_, i)
        if type(i) ~= "number" or i < 0 or i > 100 then error("CRASH: 头衔要传 Index，不能传 Hash") end
        return i == 0
      end}) end}) or nil
  return mk("Player", {
    GetID = function() return p.id end, IsAlive = function() return true end, IsMajor = function() return p.major end,
    IsBarbarian = function() return p.id == 63 end, IsTurnActive = function() if p.id == 0 then return ACTIVE end return not ACTIVE end,
    GetScore = function() return 100 + p.id * 5 end, GetEra = function() return 1 end, GetTeam = function() return p.id end,
    GetCities = function() local l = mine(cities) return mk("Cities", {Members = members(l), GetCapitalCity = function() return l[1] end, GetCount = function() return #l end}) end,
    GetUnits = function() local l = mine(units) return mk("Units", {Members = members(l), GetCount = function() return #l end}) end,
    GetTechs = function() return techsObj end, GetCulture = function() return cultureObj end,
    GetTreasury = function() return mk("Treasury", {GetGoldBalance = function() return p.gold end, GetGoldYield = function() return 20.0 end, GetTotalMaintenance = function() return 8.0 end}) end,
    GetReligion = function() return mk("Religion", {GetFaithBalance = function() return 30.0 end, GetPantheon = function() return p.pantheon end,
      GetReligionTypeCreated = function() return -1 end, GetReligionInMajorityOfCities = function() return -1 end, GetFaithYield = function() return 2 end}) end,
    GetDiplomacy = function() return mk("Diplomacy", {
      HasMet = function(_, i) return players[i] ~= nil and i < 60 end, IsAtWarWith = function(_, i) return i == 63 or p.wars[i] or false end,
      GetVisibilityOn = function() return 1 end, HasDelegationAt = function() return false end, HasEmbassyAt = function() return false end,
      HasOpenBordersFrom = function(_, i) return i == 2 end,
      HasDefensivePact = function() return false end, IsDiplomaticActionValid = function() return true end, CanDeclareWarOn = function() return true end,
      GetAllianceType = function() return -1 end, GetAllianceLevel = function() return 1 end,
      GetGrievancesAgainst = XP2 and function() return 0 end or nil}) end,
    GetDiplomaticAI = function() return mk("DiplomaticAI", {GetDiplomaticStateIndex = function(_, me) return players[me].wars[p.id] and 6 or 3 end,
      GetDiplomaticModifiers = function() return {{Score = -3, Text = "你在他们家门口驻军"}} end}) end,
    GetAgendaTypes = function() return {0, 1} end,
    GetInfluence = function() return mk("Influence", {CanReceiveInfluence = function() return not p.major end, GetSuzerain = function() return -1 end,
      GetTokensToGive = function() return p.envoys end, GetTokensReceived = function() return 1 end, CanGiveTokensToPlayer = function() return p.envoys > 0 end}) end,
    GetResources = function() return mk("Resources", {GetResourceAmount = function(_, i) return i % 5 == 0 and 2 or 0 end,
      GetResourceStockpileCap = XP2 and function() return 50 end or nil, GetResourceAccumulationPerTurn = XP2 and function() return 2 end or nil,
      GetUnitResourceDemandPerTurn = XP2 and function() return 0 end or nil}) end,
    GetStats = function() return mk("Stats", {GetMilitaryStrength = function() return 120 + p.id * 10 end, GetNumTechsResearched = function() return 12 end,
      GetNumCivicsCompleted = function() return 8 end, GetScienceVictoryPoints = XP2 and function() return 0 end or nil,
      GetScienceVictoryPointsTotalNeeded = XP2 and function() return 50 end or nil, GetDiplomaticVictoryPoints = XP2 and function() return 1 end or nil,
      GetNumProjectsAdvanced = function(_, i) return (p.projects or {})[GI.Projects[i].ProjectType] or 0 end,
      GetTourism = function() return 3 end, GetNumCitiesFollowingReligion = function() return 0 end}) end,
    GetTrade = function() return mk("Trade", {GetOutgoingRouteCapacity = function() return 2 end, GetNumOutgoingRoutes = function() return 1 end}) end,
    GetGreatPeoplePoints = function() return mk("GPP", {GetPointsTotal = function() return 40 end, GetPointsPerTurn = function() return 2 end}) end,
    GetGovernors = govs and function() return govs end or nil, GetFavor = XP2 and function() return 20 end or nil,
    GetGrandStrategicAI = function() return mk("GrandAI", {
      GetTechRecommendations = function() return {{TechHash = techs[7].Hash, TechScore = 40}, {TechHash = techs[9].Hash, TechScore = 90}} end,
      GetCivicsRecommendations = function() return {{CivicHash = civics[6].Hash, CivicScore = 10}} end,
      GetSettlementRecommendations = function() return {{SettlingLocation = SIM.goodSpot()}} end}) end})
end

function SIM.addPlayer(id, major, civ, leader)
  local p = {id = id, major = major, civ = civ, leader = leader, techs = {}, civics = {}, wars = {}, gold = 300.0, envoys = 1, govPoints = 2,
             pantheon = -1, slots = {{0, -1}, {1, -1}}, gov = 0}
  for i = 1, 12 do p.techs[techs[i].TechnologyType] = i ~= 7 and i ~= 9 end
  for i = 1, 5 do p.civics[civics[i].CivicType] = true end
  p.research, p.civic = techs[7].TechnologyType, civics[6].CivicType
  players[id] = p
  p.obj = playerObj(p)
  return p
end

Players = setmetatable({}, {__index = function(_, i) return players[i] and players[i].obj or nil end})
PlayerConfigurations = setmetatable({}, {__index = function(_, i)
  local p = players[i]
  if p == nil then return nil end
  return mk("Config", {GetCivilizationShortDescription = function() return p.civ end, GetLeaderName = function() return p.leader end,
    GetPlayerName = function() return p.civ end, GetLeaderTypeName = function() return i == 0 and "LEADER_QIN" or p.major and "LEADER_CIV1" or "LEADER_CS" end,
    GetCivilizationTypeName = function() return i == 0 and "CIVILIZATION_CHINA" or "CIVILIZATION_CIV1" end,
    GetHandicapTypeID = function() return hashOf.DIFFICULTY_KING end,
    GetMapPins = function() return SIM.pins end, GetMapPin = function(_, x, y) return SIM.pin(x, y) end,
    DeleteMapPin = function(_, id) SIM.unpin(id) end})
end})
SIM.pins = {}
function SIM.pin(x, y)
  COUNT.writes = COUNT.writes + 1
  local d = {x = x, y = y, name = "", id = #SIM.pins + 1}
  SIM.pins[#SIM.pins + 1] = mk("Pin", {GetID = function() return d.id end, GetName = function() return d.name end, GetHexX = function() return d.x end,
    GetHexY = function() return d.y end, SetName = function(_, n) d.name = n end, SetIconName = function() end})
  return SIM.pins[#SIM.pins]
end
function SIM.unpin(id) COUNT.writes = COUNT.writes + 1 for i, p in ipairs(SIM.pins) do if p:GetID() == id then table.remove(SIM.pins, i) return end end end

local function revealed(x, y) for _, c in ipairs(cities) do if c.owner == 0 and dist(c.x, c.y, x, y) <= 14 then return true end end return false end
local function visible(x, y) for _, c in ipairs(cities) do if c.owner == 0 and dist(c.x, c.y, x, y) <= 7 then return true end end return false end
local function xy(a, b) if b == nil then return a % W, math.floor(a / W) end return a, b end
PlayersVisibility = setmetatable({}, {__index = function()
  return mk("Visibility", {IsRevealed = function(_, a, b) return revealed(xy(a, b)) end, IsVisible = function(_, a, b) return visible(xy(a, b)) end})
end})

local function settleable(d)
  if d.water or d.mountain or (d.owner > 0) then return false end
  for _, c in ipairs(cities) do if dist(c.x, c.y, d.x, d.y) <= 3 then return false end end
  return true
end
function SIM.water()
  local a, b, c, no = {}, {}, {}, {}
  for i, d in ipairs(plots) do
    if revealed(d.x, d.y) and not d.water then
      if not settleable(d) then no[#no + 1] = i - 1
      elseif d.river then a[#a + 1] = i - 1
      else
        local coast = false
        for _, n in ipairs(around(d.x, d.y)) do local q = P(n[1], n[2]) if q and q.water then coast = true end end
        if coast then b[#b + 1] = i - 1 else c[#c + 1] = i - 1 end
      end
    end
  end
  return a, b, c, no
end
function SIM.goodSpot() local a = SIM.water() return a[1] end

-- 能造什么：前置科技满足、建筑要有对应区域、没造过
function SIM.canProduce(c, h)
  local p = players[c.owner]
  for _, kind in ipairs({"Units", "Buildings", "Districts", "Projects"}) do
    local r = GI[kind][h]
    if r and r.Hash == h then
      if r.TraitType and not r.mine then return false end
      if r.PrereqTech and not hasTech(p, r.PrereqTech) then return false end
      if kind == "Buildings" then
        if c.has[r.BuildingType] then return false end
        if r.PrereqDistrict and r.PrereqDistrict ~= "DISTRICT_CITY_CENTER" then
          for _, d in ipairs(c.districts) do if d[1] == r.PrereqDistrict then return true end end
          return false
        end
      elseif kind == "Districts" then
        for _, d in ipairs(c.districts) do if d[1] == r.DistrictType then return false end end
        return r.PrereqTech ~= nil or r.PrereqCivic ~= nil and p.civics[r.PrereqCivic] or false
      elseif kind == "Projects" then return false end
      return true
    end
  end
  return false
end
function SIM.cost(h)
  for _, kind in ipairs({"Units", "Buildings", "Districts", "Projects"}) do local r = GI[kind][h] if r and r.Hash == h then return r.Cost end end
  return 0
end
function SIM.turns(c, h) return math.max(1, math.ceil(SIM.cost(h) / c.prod)) end

-- ------------------------------------------------------------------ 其他全局

local function enum(name) return setmetatable({}, {__index = function(_, k)
  local h = 7
  for i = 1, #k do h = (h * 31 + k:byte(i)) % 1000003 end
  return h
end}) end
CityOperationTypes, UnitOperationTypes, UnitCommandTypes, UnitCommandResults = enum("c"), enum("u"), enum("k"), enum("r")
MilitaryFormationTypes = enum("m")
DealItemTypes = {GOLD = 1, RESOURCES = 2, AGREEMENTS = 3}
DefenseTypes = {DISTRICT_GARRISON = 1, DISTRICT_OUTER = 2}

Locale = static("Locale", {Lookup = function(s, ...)
  if s == nil then error("Locale.Lookup 要传字符串") end
  return CFG.names[s] or tostring(s)
end})
Game = static("Game", {
  GetLocalPlayer = function() return 0 end, GetCurrentGameTurn = function() return TURN end, GetGameSpeedType = function() return 0 end,
  IsVictoryEnabled = function() return true end, GetGameEndTurn = function() return 501 end,
  GetWorldCongress = XP2 and function() return mk("Congress", {GetMeetingStatus = function() return {TurnsLeft = 12} end, IsInSession = function() return false end}) end or nil,
  GetEras = XP1 and function() return mk("Eras", {
    GetCurrentEra = function() return 1 end, GetPlayerCurrentScore = function() return 12 end, GetPlayerDarkAgeThreshold = function() return 11 end,
    GetPlayerGoldenAgeThreshold = function() return 23 end, GetPlayerNumAllowedCommemorations = function() return 1 end,
    GetPlayerActiveCommemorations = function() return {0} end, GetPlayerCommemorateChoices = function() return {} end,
    HasHeroicGoldenAge = function() return false end, HasGoldenAge = function() return false end, HasDarkAge = function() return false end,
    GetNextEraCountdown = function() return 15 end}) end or nil,
  GetGreatPeople = function() return mk("GreatPeople", {GetTimeline = function() return {{Class = 0, Individual = 0, Cost = 60}} end, CanRecruitPerson = function() return false end}) end,
  GetReligion = function() return mk("GameReligion", {GetMinimumFaithNextPantheon = function() return 25 end}) end})
GameConfiguration = static("GameConfiguration", {
  GetValue = function(k) if k == "GAME_SYNC_RANDOM_SEED" then return SEED end return 500 end, MakeHash = function(s) return hashOf[s] end})
UI = static("UI", {IsGameCoreBusy = function() return BUSY end, IsProcessingMessages = function() return MSGS end,
  LookAtPlot = function(x, y) if y == nil then error("要传坐标") end SIM.look = x .. "," .. y end, AddWorldViewText = function() end,
  GetAppVersion = function() return "1.0.12.sim" end})
Network = static("Network", {BroadcastPlayerInfo = function() end})
UILens = static("UILens", {CreateLensLayerHash = function() return 1 end, ClearLayerHexes = function() end, ToggleLayerOff = function() end})
UnitManager = static("UnitManager", {
  CanStartCommand = function(u, cmd)
    for _, x in ipairs(units) do if x.obj == u then
      if cmd == UnitCommandTypes.PROMOTE then return x.promo or false, {[UnitCommandResults.PROMOTIONS] = x.promo and {1, 2} or {}} end
      return x.type == "UNIT_WARRIOR"
    end end
  end,
  CanStartOperation = function(_, op, _, at)
    if op == UnitOperationTypes.BUILD_IMPROVEMENT then error("CRASH: 反复试探改良设施") end
    for _, v in pairs(at or {}) do if type(v) == "table" then error("CRASH: 参数里有嵌套的表") end end
    return true
  end})
CityManager = static("CityManager", {
  GetCity = function(owner, i) local n = -1 for _, c in ipairs(cities) do if c.owner == owner then n = n + 1 if n == i then return c.obj end end end end,
  CanStartOperation = function() return true end,
  GetOperationTargets = function(city)
    local list, cx, cy = {}, city:GetX(), city:GetY()
    for _, a in ipairs(around(cx, cy)) do list[#list + 1] = a[2] * W + a[1] % W end
    return {plots = list}
  end})
Cities = static("Cities", {GetPlotPurchaseCity = function(p)
  local d = type(p) == "number" and plots[p + 1] or P(p:GetX(), p:GetY())
  return d and d.city and d.city.obj or nil
end})
PlayerManager = static("PlayerManager", {GetAliveMajors = function() local out = {} for i = 0, 62 do if players[i] and players[i].major then out[#out + 1] = players[i].obj end end return out end})
NotificationManager = static("NotificationManager", {
  GetList = function() return {1, 2} end,
  Find = function(_, id) return mk("Notification", {IsDismissed = function() return false end,
    GetTypeName = function() return id == 1 and "NOTIFICATION_CHOOSE_CITY_PRODUCTION" or "NOTIFICATION_WONDER_COMPLETED" end,
    GetMessage = function() return id == 1 and "选择生产" or "奇观建成" end, GetAddedTurn = function() return TURN end,
    GetLocation = function() return 10, 20 end}) end})
DealManager = static("DealManager", {GetPlayerDeals = function() return {} end})

-- ------------------------------------------------------------------ 开局：中国 5 城，对面 5 个文明、4 个城邦

SIM.addPlayer(0, true, "中国", "秦始皇")
for i = 1, 5 do SIM.addPlayer(i, true, "文明" .. i, "领袖" .. i) end
for i = 8, 11 do SIM.addPlayer(i, false, "城邦" .. i, "城邦" .. i) end
SIM.addPlayer(62, false, "自由城市", "")
SIM.addPlayer(63, false, "蛮族", "")
SIM.addCity(0, 10, 20, "长沙", {pop = 9, prod = 18.0, has = {"MONUMENT", "GRANARY", "LIBRARY"}, districts = {{"CAMPUS", 1, 0}}, walls = true})
SIM.addCity(0, 15, 24, "荆州", {pop = 5, item = "UNIT_BUILDER", has = {"MONUMENT"}})
SIM.addCity(0, 6, 26, "洛阳", {pop = 4, item = "BUILDING_MONUMENT"})
SIM.addCity(0, 14, 15, "成都", {pop = 3, item = "DISTRICT_CAMPUS"})
SIM.addCity(0, 4, 4, "蓟", {pop = 2, walls = true})  -- 紧挨地图上边缘
for i = 1, 5 do
  SIM.addCity(i, 30 + i * 9, 12 + i * 6, "外城" .. i, {pop = 6})
  SIM.addCity(i, 34 + i * 8, 40 - i * 5, "外城副" .. i, {pop = 4})
end
for i = 8, 11 do SIM.addCity(i, 20 + i, 30 + i, "城邦" .. i, {pop = 4}) end
SIM.addUnit(0, "UNIT_WARRIOR", 10, 20, {promo = true})
SIM.addUnit(0, "UNIT_ARCHER", 9, 22)
SIM.addUnit(0, "UNIT_BUILDER", 11, 21)
SIM.addUnit(0, "UNIT_SETTLER", 16, 20)
SIM.addUnit(0, "UNIT_SCOUT", 5, 1)
SIM.addUnit(0, "UNIT_SPY", 40, 18)
SIM.addUnit(63, "UNIT_WARRIOR", 8, 23, {damage = 40})
SIM.addUnit(63, "UNIT_ARCHER", 11, 24)
SIM.addUnit(1, "UNIT_WARRIOR", 14, 22)
SIM.addUnit(9, "UNIT_WARRIOR", 12, 17)
for i = 1, 30 do SIM.addUnit(1 + i % 5, "UNIT_WARRIOR", 40 + i, 30) end

-- 按环境执行一段代码。游戏核心环境里没有界面那一套
local UI_ONLY = {UI = true, UnitManager = true, CityManager = true, NotificationManager = true, DealManager = true, UILens = true}
function EXEC(ctx, code)
  CTX = ctx
  local f, err = loadstring(code)
  if f == nil then return "ERR:Syntax Error: " .. tostring(err) end
  if ctx ~= "InGame" then
    setfenv(f, setmetatable({}, {__index = function(_, k) if UI_ONLY[k] then return nil end return _G[k] end}))
  end
  local ok, e = pcall(f)
  if not ok then return "ERR:Runtime Error: " .. tostring(e) end
  return nil
end
