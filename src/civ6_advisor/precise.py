"""把 civ6-mcp 读到的原始数据校正成规则能直接用的口径。

civ6-mcp 是给「替玩家操作游戏」的 AI 写的，有些字段的含义和建议规则想要的不一样：
- 宜居度给的是「需要 + 现有」，不是盈余；游戏界面显示的是「现有 - 需要」；
- 未改良资源、被掠夺改良的列表被逗号拆碎了；
- 区域带坐标（DISTRICT_CAMPUS@12,7），而且不含市中心；
- 单位能不能晋升固定返回「不能」（它在结束回合时另查）；
- build_charges 对大人物、传教士也有值；
- 总督可升的头衔没有按前置条件过滤；
- 城市可攻击目标含中立单位，距离也放宽到 3 格（实际射程 2）。

所有校正集中在这里，规则层不用再各自处理。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from civ_mcp.lua._helpers import SENTINEL

BARBARIAN = 63

# InGame 环境，只读。每段独立 pcall：缺哪个接口就少哪项数据，不影响其他项
PRECISE_LUA = (
    r"""
local me = Game.GetLocalPlayer()
local p = Players[me]
pcall(function()
  for _, c in p:GetCities():Members() do
    pcall(function()
      local g = c:GetGrowth()
      print("AMEN|" .. c:GetID() .. "|" .. g:GetAmenities() .. "|" .. g:GetAmenitiesNeeded())
    end)
  end
end)
pcall(function()
  local w = Map.GetGridSize()
  print("WRAP|" .. (Map.IsWrapX() and w or 0))
end)
-- 和游戏自己的单位面板用同一个判断
pcall(function()
  for _, u in p:GetUnits():Members() do
    pcall(function()
      local info = GameInfo.Units[u:GetType()]  -- 只问战斗单位：间谍在某些状态下会让这类接口崩溃
      if u:GetX() ~= -9999 and info and (info.Combat or 0) > 0 then
        local ok, res = UnitManager.CanStartCommand(u, UnitCommandTypes.PROMOTE, true, true)
        local list = ok and res and res[UnitCommandResults.PROMOTIONS]
        if list and #list > 0 then print("UPROMO|" .. u:GetID()) end
      end
    end)
  end
end)
pcall(function()
  print("PANCOST|" .. math.floor(Game.GetReligion():GetMinimumFaithNextPantheon()))
end)
-- 总督：前置满足、还没拿的头衔
pcall(function()
  local govs = p:GetGovernors()
  local pre = {}
  for row in GameInfo.GovernorPromotionPrereqs() do
    pre[row.GovernorPromotionType] = pre[row.GovernorPromotionType] or {}
    table.insert(pre[row.GovernorPromotionType], row.PrereqGovernorPromotion)
  end
  for row in GameInfo.Governors() do
    pcall(function()
      if govs:HasGovernor(row.Hash) then
        local g = govs:GetGovernor(row.Hash)
        print("GOVSEEN|" .. row.GovernorType)
        for set in GameInfo.GovernorPromotionSets() do
          if set.GovernorType == row.GovernorType then
            local promo = GameInfo.GovernorPromotions[set.GovernorPromotion]
            if promo and not g:HasPromotion(promo.Index) then
              local need = pre[promo.GovernorPromotionType]
              local met = need == nil
              for _, t in ipairs(need or {}) do
                local q = GameInfo.GovernorPromotions[t]
                if q and g:HasPromotion(q.Index) then met = true end
              end
              if met then print("GOVOK|" .. row.GovernorType .. "|" .. promo.GovernorPromotionType) end
            end
          end
        end
      end
    end)
  end
end)
print("""
    + f'"{SENTINEL}"'
    + ")\n"
)


@dataclass
class Precise:
    amenities: dict[int, tuple[int, int]] = field(default_factory=dict)  # 城市 → (现有, 需要)
    promotable: set[int] = field(default_factory=set)  # 可以晋升的单位 id
    wrap: int = 0  # 地图左右相连时的宽度
    pantheon_cost: int = 0  # 0 = 没读到
    governors: dict[str, set[str]] = field(default_factory=dict)  # 总督 → 现在能升的头衔


def _int(s: str) -> int:
    return int(float(s))


def parse_precise(lines: list[str]) -> Precise:
    x = Precise()
    for ln in lines:
        a = ln.split("|")
        try:
            if a[0] == "AMEN":
                x.amenities[_int(a[1])] = (_int(a[2]), _int(a[3]))
            elif a[0] == "UPROMO":
                x.promotable.add(_int(a[1]))
            elif a[0] == "WRAP":
                x.wrap = _int(a[1])
            elif a[0] == "PANCOST":
                x.pantheon_cost = _int(a[1])
            elif a[0] == "GOVSEEN":
                x.governors.setdefault(a[1], set())
            elif a[0] == "GOVOK":
                x.governors.setdefault(a[1], set()).add(a[2])
        except (ValueError, IndexError):
            continue
    return x


def hostile_ids(sit) -> set[int]:
    """会打我们的人：蛮族、交战文明，以及交战中的城邦和自由城市。
    威胁扫描只在交战时才会列出城邦单位，所以列出来的非主要文明都是敌人。"""
    ids = {BARBARIAN} | {c.player_id for c in sit.diplomacy if c.is_at_war}
    return ids | {t.owner_id for t in sit.threats if getattr(t, "is_city_state", False)}


def is_builder(u) -> bool:
    return "BUILDER" in u.unit_type.upper() and u.build_charges > 0


_AT = re.compile(r"@(-?\d+),(-?\d+)")
_ITEM = re.compile(r"[A-Z0-9_]+@-?\d+,-?\d+")


def _rejoin(parts) -> list[str]:
    """上游用逗号拼接 'IVORY@20,14'，又按逗号拆开，坐标会被拆成碎片；拼回去重新识别。"""
    return _ITEM.findall(",".join(parts or []))


ALL_PARTS = frozenset({"cities", "units", "government", "governors", "tech"})


def normalize(sit, x: Precise | None, parts=ALL_PARTS) -> None:
    """就地校正刚读到的那几项。每份数据只能校正一次，沿用的旧数据不要放进 parts。"""
    from civ6_advisor.geo import set_wrap

    if x:
        set_wrap(x.wrap)
    else:
        x = Precise()
    if "cities" in parts:
        _cities(sit, x)
    if "units" in parts:
        for u in sit.units:
            if u.unit_id in x.promotable:
                u.needs_promotion = True
    if "government" in parts and sit.government and (sit.government.government_type or "").upper() == "NONE":
        sit.government.government_type = ""
    if "governors" in parts and sit.governors:
        for g in sit.governors.appointed:
            ok = x.governors.get(g.governor_type)
            g.available_promotions = [
                p for p in g.available_promotions or []
                if (p.promotion_type in ok if ok is not None else p.level == 1)]
    if "tech" in parts and sit.tech:
        # 上游的市政回合数用总价去除，没扣掉已有进度
        cul = sit.overview.culture_yield
        for c in sit.tech.available_civics:
            if cul > 0 and c.cost > 0:
                c.turns = max(1, math.ceil(c.cost * (100 - min(c.progress_pct, 100)) / 100 / cul))
    if x.pantheon_cost or parts is ALL_PARTS:
        sit.pantheon_cost = x.pantheon_cost or round(25 * (sit.overview.speed_cost_multiplier or 100) / 100)


def _cities(sit, x: Precise) -> None:
    from civ6_advisor.geo import hex_distance

    hostile = hostile_ids(sit)
    enemy_at = {(t.x, t.y) for t in sit.threats if t.owner_id in hostile}
    for c in sit.cities:
        raw = c.districts or []
        c.district_plots = [d for d in raw if "@" in d]  # 带坐标的原样留一份，给 civ6-mcp 的叙述函数用
        taken = {(int(m[1]), int(m[2])) for d in raw if (m := _AT.search(d))} | {(c.x, c.y)}
        c.districts = ["DISTRICT_CITY_CENTER"] + [d.split("@")[0] for d in raw if "CITY_CENTER" not in d]
        # 资源被城市或区域压住以后已经生效，不用再改良
        c.unimproved_resources = [r for r in _rejoin(c.unimproved_resources)
                                  if not (m := _AT.search(r)) or (int(m[1]), int(m[2])) not in taken]
        c.pillaged_improvements = _rejoin(c.pillaged_improvements)
        have_need = x.amenities.get(c.city_id)
        c.amenities = have_need[0] - have_need[1] if have_need else 0  # 读不到就当正常，不乱报警
        c.attack_targets = [t for t in c.attack_targets or [] if (m := _AT.search(t))
                            and (int(m[1]), int(m[2])) in enemy_at
                            and hex_distance(c.x, c.y, int(m[1]), int(m[2])) <= 2]
