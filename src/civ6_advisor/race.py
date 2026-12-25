"""胜利竞赛的细节：太空项目做到哪了、回合上限、世界议会还有几回合、谁还没来旅游、别国首都在哪。

单独一条查询：万一哪个游戏版本读它会出事，只跳过这一项，商路伟人那些照常。
每一段各自包在 pcall 里，原版没有世界议会就跳过。用的都是官方「世界排名」「贸易」界面自己在用的接口。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from civ6_advisor.queries import _END, _HEAD

RACE_LUA = _HEAD + r"""
local majors = {}
for _, q in ipairs(PlayerManager.GetAliveMajors()) do
  if q:GetID() ~= me and dip:HasMet(q:GetID()) then majors[#majors + 1] = q end
end
-- 太空项目：花费、做完几次、投入了多少、要什么科技；对手做完了几个
pcall(function()
  local list, queues = {}, {}
  for r in GameInfo.Projects() do
    if r.ProjectType:find("^PROJECT_LAUNCH_") or r.PrereqDistrict == "DISTRICT_SPACEPORT" then list[#list + 1] = r end
  end
  for _, c in p:GetCities():Members() do queues[#queues + 1] = c:GetBuildQueue() end
  for _, r in ipairs(list) do
    local done, cost, prog = 0, r.Cost or 0, 0
    pcall(function() done = p:GetStats():GetNumProjectsAdvanced(r.Index) end)
    for i, bq in ipairs(queues) do
      pcall(function()
        if i == 1 then cost = bq:GetProjectCost(r.Index) end
        prog = math.max(prog, bq:GetProjectProgress(r.Index))
      end)
    end
    print("PROJECT|" .. r.ProjectType .. "|" .. math.floor(cost) .. "|" .. done .. "|" .. math.floor(prog) .. "|" .. (r.PrereqTech or ""))
  end
  for _, q in ipairs(majors) do
    local n = 0
    for _, r in ipairs(list) do
      if r.ProjectType:find("^PROJECT_LAUNCH_") and q:GetStats():GetNumProjectsAdvanced(r.Index) > 0 then n = n + 1 end
    end
    print("LAUNCHED|" .. q:GetID() .. "|" .. n)
  end
end)
-- 回合上限：接口返回的是最后一回合的下一回合，0 表示没有上限
pcall(function() print("LIMIT|" .. Game.GetGameEndTurn()) end)
pcall(function() print("CONGRESS|" .. Game.GetWorldCongress():GetMeetingStatus().TurnsLeft) end)
-- 旅游：每回合总量；每个遇见的文明来了多少游客、有没有向我们开放边境、我们有没有商路过去
pcall(function()
  print("TOURISM|" .. math.floor(p:GetStats():GetTourism()))
  local routes = {}
  for _, c in p:GetCities():Members() do
    pcall(function() for _, r in ipairs(c:GetTrade():GetOutgoingRoutes()) do routes[r.DestinationCityPlayer] = true end end)
  end
  for _, q in ipairs(majors) do
    local id, n, open = q:GetID(), 0, false
    pcall(function() n = cu:GetTouristsFrom(id) end)
    pcall(function() open = dip:HasOpenBordersFrom(id) end)
    print("VISITORS|" .. id .. "|" .. n .. "|" .. (open and 1 or 0) .. "|" .. (routes[id] and 1 or 0))
  end
end)
-- 位置已经探明的别国原首都
pcall(function()
  for _, q in ipairs(majors) do
    for _, c in q:GetCities():Members() do
      if c:IsOriginalCapital() and vis:IsRevealed(c:GetX(), c:GetY()) then
        print("CAPITAL|" .. q:GetID() .. "|" .. c:GetX() .. "|" .. c:GetY() .. "|" .. L(c:GetName()))
      end
    end
  end
end)
""" + _END


@dataclass
class SpaceProject:
    type: str  # PROJECT_LAUNCH_MOON_LANDING
    cost: int
    done: int  # 做完过几次
    progress: int  # 现在投入了多少（进度最快的那座城）
    tech: str  # 要什么科技

    @property
    def launch(self) -> bool:
        """胜利必须的那几个；其余是加速用的激光站。"""
        return self.type.startswith("PROJECT_LAUNCH_")


@dataclass
class Visitors:
    id: int
    count: int  # 从那边来了多少游客
    open_borders: bool  # 对方向我们开放边境
    route: bool  # 我们有商路过去


@dataclass
class Capital:
    holder: int  # 现在在谁手里
    x: int
    y: int
    name: str


@dataclass
class Race:
    projects: list[SpaceProject] = field(default_factory=list)
    launched: dict[int, int] = field(default_factory=dict)  # 遇见的对手 → 做完了几个太空项目
    last_turn: int = 0  # 最后一回合是第几回合，0 = 没有上限或没读到
    congress_in: int = -1  # 世界议会还有几回合开会（读取那一刻），-1 = 没有
    tourism: int = 0  # 每回合旅游
    visitors: list[Visitors] = field(default_factory=list)
    capitals: list[Capital] = field(default_factory=list)
    turn: int = 0  # 哪一回合读的

    @property
    def launches(self) -> list[SpaceProject]:
        return [p for p in self.projects if p.launch]

    @property
    def lasers(self) -> list[SpaceProject]:
        return [p for p in self.projects if not p.launch]

    def congress(self, now: int) -> int | None:
        """世界议会还有几回合开；没有就是 None。读完以后过了几回合也算进去。"""
        if self.congress_in < 0:
            return None
        return max(0, self.congress_in - max(0, now - self.turn))


ORDER = ("SATELLITE", "MOON", "MARS", "EXOPLANET")  # 太空项目只能按这个顺序做


def _step(p: SpaceProject) -> int:
    return next((i for i, k in enumerate(ORDER) if k in p.type), len(ORDER))


def parse_race(lines: list[str], turn: int = 0) -> Race:
    r = Race(turn=turn)
    for ln in lines:
        p = ln.split("|")
        try:
            if p[0] == "PROJECT":
                r.projects.append(SpaceProject(p[1], int(p[2]), int(p[3]), int(p[4]), p[5]))
            elif p[0] == "LAUNCHED":
                r.launched[int(p[1])] = int(p[2])
            elif p[0] == "LIMIT":
                r.last_turn = max(0, int(p[1]) - 1)
            elif p[0] == "CONGRESS":
                r.congress_in = int(p[1])
            elif p[0] == "TOURISM":
                r.tourism = int(p[1])
            elif p[0] == "VISITORS":
                r.visitors.append(Visitors(int(p[1]), int(p[2]), p[3] == "1", p[4] == "1"))
            elif p[0] == "CAPITAL":
                r.capitals.append(Capital(int(p[1]), int(p[2]), int(p[3]), p[4]))
        except (ValueError, IndexError):
            continue
    r.projects.sort(key=lambda p: (not p.launch, _step(p), p.cost, p.type))
    return r
