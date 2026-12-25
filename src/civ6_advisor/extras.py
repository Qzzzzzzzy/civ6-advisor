"""补充数据：贸易路线容量、大人物进度、战略资源库存、奢侈品数量、现有交易的到期时间。

一次固定的只读 Lua 查询（InGame 环境），每一项都包在 pcall 里，读不到就跳过。
civ6-mcp 自带的大人物查询会为每个大人物遍历整张 ModifierArguments 表，很重；
这里只读计算建议需要的几个数，几毫秒就能跑完。

这些数据变化慢，军师每隔几回合才读一次（见 game.SLOW_EVERY）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from civ_mcp.lua._helpers import SENTINEL

EXTRAS_LUA = (
    r"""
local me = Game.GetLocalPlayer()
local p = Players[me]
if p == nil then print("ERR|no player") print("---END---") return end
local function clean(s) return (tostring(s or ""):gsub("|", "/")) end

-- 贸易路线
pcall(function()
  local tr = p:GetTrade()
  local cap = tr:GetOutgoingRouteCapacity()
  local active = -1
  pcall(function() active = tr:GetNumOutgoingRoutes() end)
  local traders = 0
  for _, u in p:GetUnits():Members() do
    local info = GameInfo.Units[u:GetType()]
    if info and info.MakeTradeRoute and u:GetX() ~= -9999 then traders = traders + 1 end
  end
  print("TRADE|" .. cap .. "|" .. active .. "|" .. traders)
end)

-- 大人物：时间线上还没人招募的，我方点数
pcall(function()
  local gp = Game.GetGreatPeople()
  local pts = p:GetGreatPeoplePoints()
  for _, e in ipairs(gp:GetTimeline()) do
    if e.Class ~= nil and e.Individual ~= nil and (e.Claimant == nil or e.Claimant < 0) then
      local c = GameInfo.GreatPersonClasses[e.Class]
      local ind = GameInfo.GreatPersonIndividuals[e.Individual]
      if c and ind then
        local mine, per = 0, 0
        pcall(function() mine = pts:GetPointsTotal(e.Class) end)
        pcall(function() per = pts:GetPointsPerTurn(e.Class) end)
        local can = false
        pcall(function() can = gp:CanRecruitPerson(me, e.Individual) end)
        print("GP|" .. c.GreatPersonClassType .. "|" .. clean(Locale.Lookup(ind.Name)) .. "|" .. (e.Cost or 0)
              .. "|" .. math.floor(mine) .. "|" .. string.format("%.1f", per) .. "|" .. tostring(can)
              .. "|" .. tostring(ind.GreatPersonIndividualType or ""))
      end
    end
  end
end)

-- 战略资源库存、奢侈品数量
pcall(function()
  local res = p:GetResources()
  for row in GameInfo.Resources() do
    local ok = pcall(function()
      if row.ResourceClassType == "RESOURCECLASS_STRATEGIC" then
        local amt = res:GetResourceAmount(row.Index)
        local cap, acc, dem = 0, 0, 0
        pcall(function() cap = res:GetResourceStockpileCap(row.Index) end)
        pcall(function() acc = res:GetResourceAccumulationPerTurn(row.Index) end)
        pcall(function() dem = res:GetUnitResourceDemandPerTurn(row.Index) end)
        if amt > 0 or acc > 0 or dem > 0 then
          print("STRAT|" .. row.ResourceType .. "|" .. amt .. "|" .. cap .. "|" .. acc .. "|" .. dem)
        end
      elseif row.ResourceClassType == "RESOURCECLASS_LUXURY" then
        local amt = res:GetResourceAmount(row.Index)
        if amt > 0 then print("LUX|" .. row.ResourceType .. "|" .. amt) end
      end
    end)
  end
end)

-- 现有交易（和每个已相遇的主要文明）
pcall(function()
  local turn = Game.GetCurrentGameTurn()
  local diplo = p:GetDiplomacy()
  for _, other in ipairs(PlayerManager.GetAliveMajors()) do
    local oid = other:GetID()
    if oid ~= me and diplo:HasMet(oid) then
      local okD, deals = pcall(function() return DealManager.GetPlayerDeals(me, oid) end)
      if okD and deals then
        local oname = clean(Locale.Lookup(PlayerConfigurations[oid]:GetCivilizationShortDescription()))
        for _, deal in ipairs(deals) do
          pcall(function()
            for item in deal:Items() do
              local endt = -1
              pcall(function() endt = item:GetEndTurn() end)
              local kind = item:GetType()
              local from = item:GetFromPlayerID()
              local amount = 0
              pcall(function() amount = item:GetAmount() end)
              local vname = ""
              pcall(function()
                local vt = item:GetValueType()
                if kind == DealItemTypes.RESOURCES and GameInfo.Resources[vt] then vname = GameInfo.Resources[vt].ResourceType end
              end)
              local k = "OTHER"
              if kind == DealItemTypes.RESOURCES then k = "RESOURCE"
              elseif kind == DealItemTypes.GOLD then k = "GOLD"
              elseif kind == DealItemTypes.AGREEMENTS then k = "AGREEMENT" end
              local left = endt >= 0 and (endt - turn) or -1
              print("DEAL|" .. oname .. "|" .. k .. "|" .. (from == me and 1 or 0) .. "|" .. vname .. "|" .. amount .. "|" .. left)
            end
          end)
        end
      end
    end
  end
end)

-- 时代：当前是什么时代、离下个时代几回合、有没有没选的着力点（原版没有这套系统，读不到就跳过）
pcall(function()
  local eras = Game.GetEras()
  local age = "NORMAL"
  if eras:HasHeroicGoldenAge(me) then age = "HEROIC"
  elseif eras:HasGoldenAge(me) then age = "GOLDEN"
  elseif eras:HasDarkAge(me) then age = "DARK" end
  local cd = -1
  pcall(function() cd = eras:GetNextEraCountdown() + 1 end)
  local allowed, active = 0, {}
  pcall(function() allowed = eras:GetPlayerNumAllowedCommemorations(me) or 0 end)
  pcall(function() active = eras:GetPlayerActiveCommemorations(me) or {} end)
  local n = 0
  for _ in ipairs(active) do n = n + 1 end
  print("ERA|" .. age .. "|" .. cd .. "|" .. allowed .. "|" .. n)
  for _, a in ipairs(active) do
    local row = GameInfo.CommemorationTypes[a]
    if row then print("DEDON|" .. row.CommemorationType) end
  end
  for _, i in ipairs(eras:GetPlayerCommemorateChoices(me) or {}) do
    local row = GameInfo.CommemorationTypes[i]
    if row then
      local name, gold, norm = "", "", ""
      pcall(function() name = clean(Locale.Lookup(row.CategoryDescription)) end)
      pcall(function() gold = clean(Locale.Lookup(row.GoldenAgeBonusDescription)) end)
      pcall(function() norm = clean(Locale.Lookup(row.NormalAgeBonusDescription)) end)
      print("DEDCH|" .. row.CommemorationType .. "|" .. name .. "|" .. gold:gsub("[\r\n]+", " ") .. "|" .. norm:gsub("[\r\n]+", " "))
    end
  end
end)

-- 区域打折：每种专业区解锁没有、放了几个、建成几个（特色区域算到它替代的那种）
pcall(function()
  local MODEL = "COST_PROGRESSION_NUM_UNDER_AVG_PLUS_TECH"
  local generic = {}
  for r in GameInfo.DistrictReplaces() do generic[r.CivUniqueDistrictType] = r.ReplacesDistrictType end
  local placed, done = {}, {}
  for _, d in p:GetDistricts():Members() do
    local row = GameInfo.Districts[d:GetType()]
    if row and row.CostProgressionModel == MODEL then
      local k = generic[row.DistrictType] or row.DistrictType
      placed[k] = (placed[k] or 0) + 1
      if d:IsComplete() then done[k] = (done[k] or 0) + 1 end
    end
  end
  for row in GameInfo.Districts() do
    if row.CostProgressionModel == MODEL and generic[row.DistrictType] == nil and row.TraitType == nil then
      local ok = true
      if row.PrereqTech then ok = p:GetTechs():HasTech(GameInfo.Technologies[row.PrereqTech].Index) end
      if ok and row.PrereqCivic then ok = p:GetCulture():HasCivic(GameInfo.Civics[row.PrereqCivic].Index) end
      local k = row.DistrictType
      print("DIST|" .. k .. "|" .. (ok and 1 or 0) .. "|" .. (placed[k] or 0) .. "|" .. (done[k] or 0)
            .. "|" .. (row.CostProgressionParam1 or 0))
    end
  end
end)
-- 胜利进度：游戏自带的「世界排名」界面用的就是这些数
pcall(function()
  local on = {}
  for _, v in ipairs({"VICTORY_TECHNOLOGY", "VICTORY_CULTURE", "VICTORY_CONQUEST", "VICTORY_RELIGIOUS", "VICTORY_DIPLOMATIC"}) do
    local ok, r = pcall(function() return Game.IsVictoryEnabled(v) end)
    if ok and r then table.insert(on, v) end
  end
  print("VON|" .. table.concat(on, ","))
  local diplo = p:GetDiplomacy()
  local mine = p:GetReligion():GetReligionTypeCreated()
  local majors, follow = 0, 0
  for _, q in ipairs(PlayerManager.GetAliveMajors()) do
    local id = q:GetID()
    majors = majors + 1
    local sci, need, dip, to, stay, rel, maj = 0, 0, 0, 0, 0, -1, -1
    pcall(function() sci = q:GetStats():GetScienceVictoryPoints() end)
    pcall(function() need = q:GetStats():GetScienceVictoryPointsTotalNeeded() end)
    pcall(function() dip = q:GetStats():GetDiplomaticVictoryPoints() end)
    pcall(function() to = q:GetCulture():GetTouristsTo() end)
    pcall(function() stay = q:GetCulture():GetStaycationers() end)
    pcall(function() rel = q:GetReligion():GetReligionTypeCreated() end)
    pcall(function() maj = q:GetReligion():GetReligionInMajorityOfCities() end)
    if mine >= 0 and maj == mine then follow = follow + 1 end
    local met = id == me or diplo:HasMet(id)
    local nm = met and clean(Locale.Lookup(PlayerConfigurations[id]:GetCivilizationShortDescription())) or ""
    print("VIC|" .. id .. "|" .. nm .. "|" .. sci .. "|" .. need .. "|" .. dip .. "|" .. to .. "|" .. stay .. "|" .. rel .. "|" .. maj)
  end
  local caps = 0
  for _, c in p:GetCities():Members() do
    pcall(function() if c:IsOriginalCapital() then caps = caps + 1 end end)
  end
  print("VME|" .. me .. "|" .. caps .. "|" .. majors .. "|" .. follow)
end)
print("""
    + f'"{SENTINEL}"'
    + ")\n"
)


@dataclass
class GreatPersonEntry:
    cls: str  # GREAT_PERSON_CLASS_SCIENTIST
    name: str
    cost: int
    points: int
    per_turn: float
    can_recruit: bool
    individual: str = ""  # GREAT_PERSON_INDIVIDUAL_HYPATIA

    @property
    def turns_left(self) -> int | None:
        if self.points >= self.cost:
            return 0
        if self.per_turn <= 0:
            return None
        return int(-(-(self.cost - self.points) // self.per_turn))


@dataclass
class Stockpile:
    resource: str
    amount: int
    cap: int
    per_turn: int
    demand: int


@dataclass
class DealEntry:
    partner: str
    kind: str  # RESOURCE / GOLD / AGREEMENT / OTHER
    from_me: bool
    resource: str
    amount: int
    turns_left: int  # -1 = 未知/无期限


@dataclass
class Dedication:
    type: str  # COMMEMORATION_INFRASTRUCTURE
    name: str
    golden: str  # 黄金时代效果（游戏原文）
    normal: str


@dataclass
class DistrictCount:
    type: str
    unlocked: bool
    placed: int  # 已放下（含在造）
    done: int  # 已建成
    discount: int  # 打折幅度（%）


@dataclass
class VictoryRow:
    id: int
    name: str
    science: int  # 科技胜利点
    science_need: int
    diplomatic: int  # 外交胜利点
    visitors: int  # 来访游客
    stay: int  # 国内游客
    religion: int  # 创立的宗教，-1 没有
    majority: int  # 多数城市信的宗教，-1 没有


@dataclass
class Extras:
    trade_capacity: int | None = None
    trade_active: int | None = None  # -1 = 读不到
    traders: int = 0
    great_people: list[GreatPersonEntry] = field(default_factory=list)
    strategic: list[Stockpile] = field(default_factory=list)
    luxuries: dict[str, int] = field(default_factory=dict)
    deals: list[DealEntry] = field(default_factory=list)
    age: str = ""  # NORMAL / GOLDEN / HEROIC / DARK；空 = 没有时代系统（原版）或没读到
    era_countdown: int = -1  # 还有几回合换时代（读取那一刻），倒计时没开始时 <= 0
    ded_allowed: int = 0  # 这个时代能选几个着力点
    ded_active: list[str] = field(default_factory=list)
    ded_choices: list[Dedication] = field(default_factory=list)
    districts: list[DistrictCount] = field(default_factory=list)
    victory: list[VictoryRow] = field(default_factory=list)  # 每个主要文明一行，没遇见的名字为空
    victory_on: list[str] = field(default_factory=list)  # 开启了哪些胜利方式
    me: int = -1
    capitals: int = 0  # 我手里有几座原首都（含自己的）
    majors: int = 0
    converted: int = 0  # 有几个文明（含自己）多数城市信我的宗教
    turn: int = 0  # 读取时的回合

    @property
    def districts_done(self) -> int:
        return sum(d.done for d in self.districts)

    @property
    def districts_unlocked(self) -> int:
        return sum(1 for d in self.districts if d.unlocked)

    def discounted(self) -> list[DistrictCount]:
        """现在打折的专业区。条件（CivFanatics「District Discount Mechanism」）：
        建成总数 >= 解锁种类数，并且 建成总数 / 解锁种类数 > 这种区域已放下的数量。"""
        c, u = self.districts_done, self.districts_unlocked
        if not u or c < u:
            return []
        return [d for d in self.districts if d.unlocked and d.discount > 0 and c / u > d.placed]

    def countdown_at(self, turn: int) -> int | None:
        """按现在的回合换算倒计时；没开始倒计时返回 None。"""
        if self.era_countdown <= 0:
            return None
        return max(0, self.era_countdown - (turn - self.turn))


def _int(s: str, default: int = 0) -> int:
    try:
        return int(float(s))
    except ValueError:
        return default


def parse_extras(lines: list[str], turn: int = 0) -> Extras:
    x = Extras(turn=turn)
    for ln in lines:
        p = ln.strip().split("|")
        tag = p[0]
        try:
            if tag == "TRADE" and len(p) >= 4:
                x.trade_capacity, x.trade_active, x.traders = _int(p[1]), _int(p[2], -1), _int(p[3])
            elif tag == "GP" and len(p) >= 7:
                x.great_people.append(GreatPersonEntry(p[1], p[2], _int(p[3]), _int(p[4]),
                                                       float(p[5] or 0), p[6] == "true",
                                                       p[7] if len(p) > 7 else ""))
            elif tag == "STRAT" and len(p) >= 6:
                x.strategic.append(Stockpile(p[1], _int(p[2]), _int(p[3]), _int(p[4]), _int(p[5])))
            elif tag == "LUX" and len(p) >= 3:
                x.luxuries[p[1]] = _int(p[2])
            elif tag == "DEAL" and len(p) >= 7:
                x.deals.append(DealEntry(p[1], p[2], p[3] == "1", p[4], _int(p[5]), _int(p[6], -1)))
            elif tag == "ERA" and len(p) >= 5:
                x.age, x.era_countdown, x.ded_allowed = p[1], _int(p[2], -1), _int(p[3])
            elif tag == "DEDON" and len(p) >= 2:
                x.ded_active.append(p[1])
            elif tag == "DEDCH" and len(p) >= 5:
                x.ded_choices.append(Dedication(p[1], p[2], p[3], p[4]))
            elif tag == "VON" and len(p) >= 2:
                x.victory_on = [v for v in p[1].split(",") if v]
            elif tag == "VIC" and len(p) >= 10:
                x.victory.append(VictoryRow(_int(p[1]), p[2], *(_int(v) for v in p[3:10])))
            elif tag == "VME" and len(p) >= 5:
                x.me, x.capitals, x.majors, x.converted = (_int(v) for v in p[1:5])
            elif tag == "DIST" and len(p) >= 6:
                x.districts.append(DistrictCount(p[1], p[2] == "1", _int(p[3]), _int(p[4]), _int(p[5])))
        except (ValueError, IndexError):
            continue
    return x


GP_CN = {
    "GREAT_PERSON_CLASS_GENERAL": "大将军", "GREAT_PERSON_CLASS_ADMIRAL": "大海军将领",
    "GREAT_PERSON_CLASS_ENGINEER": "大工程师", "GREAT_PERSON_CLASS_MERCHANT": "大商人",
    "GREAT_PERSON_CLASS_PROPHET": "大预言家", "GREAT_PERSON_CLASS_SCIENTIST": "大科学家",
    "GREAT_PERSON_CLASS_WRITER": "大作家", "GREAT_PERSON_CLASS_ARTIST": "大艺术家",
    "GREAT_PERSON_CLASS_MUSICIAN": "大音乐家", "GREAT_PERSON_CLASS_COMANDANTE_GENERAL": "大将军",
}

GP_HOW = {  # 点数从哪来
    "GREAT_PERSON_CLASS_SCIENTIST": "学院区和里面的建筑",
    "GREAT_PERSON_CLASS_ENGINEER": "工业区和工业区建筑",
    "GREAT_PERSON_CLASS_MERCHANT": "商业中心和商业建筑",
    "GREAT_PERSON_CLASS_PROPHET": "圣地和圣地建筑",
    "GREAT_PERSON_CLASS_WRITER": "剧院广场和圆形剧场",
    "GREAT_PERSON_CLASS_ARTIST": "剧院广场的艺术博物馆",
    "GREAT_PERSON_CLASS_MUSICIAN": "剧院广场的广播中心",
    "GREAT_PERSON_CLASS_GENERAL": "军营和军营建筑",
    "GREAT_PERSON_CLASS_ADMIRAL": "港口和港口建筑",
}


def gp_cn(cls: str) -> str:
    return GP_CN.get(cls, cls.removeprefix("GREAT_PERSON_CLASS_").title())


# 值得专门去抢的伟人，按类型名里的关键字匹配：（有什么用，对哪几条路线才特别值；空 = 谁都值得）
GP_TIPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "ROCKEFELLER": ("每回合给石油，商路金币更多，不少玩家认为是最强伟人", ()),
    "ZHANG_QIAN": ("多一条商路", ()),
    "MARCO_POLO": ("多一条商路，再送一个商人", ()),
    "ADAM_SMITH": ("多一个经济政策槽", ()),
    "DA_VINCI": ("每个工作坊 +3 文化", ()),
    "WATT": ("送工作坊和工厂，工厂产出更多", ()),
    "TESLA": ("工厂加成更大、范围更广", ()),
    "HYPATIA": ("送图书馆，每个图书馆 +1 科技，前期很强", ()),
    "NEWTON": ("送图书馆和大学，每座大学多 2 科技", ()),
    "EINSTEIN": ("每座大学多 4 科技", ()),
    "GALILEO": ("站在山多的地方激活，挨着几座山就给几份科技", ("科技",)),
    "DARWIN": ("站在自然奇观旁边激活，一次给一大笔科技", ("科技",)),
    "GODDARD": ("以后造太空项目都快 20%", ("科技",)),
    "BRAUN": ("造太空项目快一倍", ("科技",)),
    "KWOLEK": ("造太空项目快一倍", ("科技",)),
    "KOROLEV": ("在宇航中心激活，给太空项目一大笔生产力", ("科技",)),
    "SAGAN": ("在宇航中心激活，给太空项目的生产力比谁都多", ("科技",)),
    "BREEDLOVE": ("对有商路的文明，旅游多 25%", ("文化",)),
    "BENTZ": ("对有商路的文明，旅游多 25%", ("文化",)),
    "LEAKEY": ("文物的旅游翻好几倍", ("文化",)),
    "EIFFEL": ("给奇观一大笔生产力，能用两次", ("文化",)),
    "QASIM": ("身边的兵回血很快，打仗时很关键", ("征服",)),
    "NELSON": ("送灯塔和造船厂，海战夹击加成强", ("征服",)),
    "RAJENDRA": ("海军永久加战斗力，海图上很强", ("征服",)),
    "JAMES_YOUNG": ("提前显示石油，没有石油时很有用", ("征服",)),
}


def _gp(individual: str) -> tuple[str, tuple[str, ...]]:
    u = individual.upper()
    return next((v for k, v in GP_TIPS.items() if k in u), ("", ()))


def gp_tip(individual: str) -> str:
    """这位伟人好在哪；不在名单里就是空。"""
    return _gp(individual)[0]


def gp_star(individual: str, route: str | None = None) -> bool:
    """值不值得专门去抢：有的伟人只对某条路线特别值。"""
    tip, only = _gp(individual)
    return bool(tip) and (not only or route in only)
