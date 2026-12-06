"""补充数据：贸易路线容量、大人物进度、战略资源库存、奢侈品数量、现有交易的到期时间。

一次固定的只读 Lua 查询（InGame 环境），每一项都包在 pcall 里，读不到就跳过。
civ6-mcp 自带的大人物查询会为每个大人物遍历整张 ModifierArguments 表，很重；
这里只读计算建议需要的几个数，几毫秒就能跑完。

这些数据变化慢，军师每隔几回合才读一次（见 overlay.EXTRAS_EVERY）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

EXTRAS_LUA = r"""
local me = Game.GetLocalPlayer()
local p = Players[me]
if p == nil then print("ERR|no player") return end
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
"""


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
class Extras:
    trade_capacity: int | None = None
    trade_active: int | None = None  # -1 = 读不到
    traders: int = 0
    great_people: list[GreatPersonEntry] = field(default_factory=list)
    strategic: list[Stockpile] = field(default_factory=list)
    luxuries: dict[str, int] = field(default_factory=dict)
    deals: list[DealEntry] = field(default_factory=list)
    turn: int = 0  # 读取时的回合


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
    "GREAT_PERSON_CLASS_SCIENTIST": "学院和学院建筑",
    "GREAT_PERSON_CLASS_ENGINEER": "工业区和工业区建筑",
    "GREAT_PERSON_CLASS_MERCHANT": "商业中心和商业建筑",
    "GREAT_PERSON_CLASS_PROPHET": "圣地和圣地建筑",
    "GREAT_PERSON_CLASS_WRITER": "剧院广场和图书馆类建筑",
    "GREAT_PERSON_CLASS_ARTIST": "剧院广场的艺术博物馆",
    "GREAT_PERSON_CLASS_MUSICIAN": "剧院广场的广播中心",
    "GREAT_PERSON_CLASS_GENERAL": "军营和军营建筑",
    "GREAT_PERSON_CLASS_ADMIRAL": "港口和港口建筑",
}


def gp_cn(cls: str) -> str:
    return GP_CN.get(cls, cls.removeprefix("GREAT_PERSON_CLASS_").title())


# 社区公认值得抢的伟人（knowledge/topics/great_people.md），按类型名关键字匹配
GP_TIPS = {
    "ROCKEFELLER": "每回合石油 + 商路金币，不少玩家认为是最强伟人",
    "KOROLEV": "直接完成一个太空项目，科技胜利必抢",
    "SAGAN": "后期相当于一个免费太空项目",
    "DA_VINCI": "每个工作坊 +3 文化",
    "WATT": "送工作坊和工厂，工厂加成",
    "TESLA": "工厂加成更大、范围更广",
    "HYPATIA": "送图书馆，每个图书馆 +1 科技，前期很强",
    "QASIM": "很强的治疗光环，打仗时很关键",
    "NELSON": "送灯塔和造船厂，海战侧翼加成强",
    "RAJENDRA": "永久海军战斗加成，海图上很强",
    "JAMES_YOUNG": "提前显示石油，没有石油时很有用",
}


def gp_tip(individual: str) -> str:
    u = individual.upper()
    return next((v for k, v in GP_TIPS.items() if k in u), "")
