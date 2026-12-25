"""补充数据的规则：贸易路线空位、大人物、战略资源、奢侈品多余、交易到期。"""

from __future__ import annotations

import math

from civ6_advisor.extras import GP_HOW, gp_cn, gp_star, gp_tip
from civ6_advisor.game import Situation
from civ6_advisor.names import resource_cn
from civ6_advisor.rules.base import Finding, Priority, rule


@rule
def trade_capacity(sit: Situation):
    x = sit.extras
    if x is None or not x.trade_capacity:
        return
    active = x.trade_active if x.trade_active is not None and x.trade_active >= 0 else None
    queued = sum(1 for c in sit.cities if (c.currently_building or "").upper() == "UNIT_TRADER")
    if active is not None and x.traders > active:
        n = x.traders - active
        yield Finding(Priority.HIGH, "经济", f"{n} 个商人没在跑商路",
                      f"商路上限 {x.trade_capacity}，在跑 {active} 条。商人闲着什么也不产出。",
                      "选中商人开一条路线，收益归出发的那座城：想扶新城，就从新城去区域多的大城；想要金币，就去别国或者城邦。")
        return
    from civ6_advisor.production import plan_idle

    used = active if active is not None else x.traders
    for bought, picks in plan_idle(sit).values():  # 空闲城市那条里已经让它造或买商人了
        queued += any(i == "UNIT_TRADER" for i in ([bought[1].item_name] if bought else []) + [p.item for p in picks[:1]])
    free = x.trade_capacity - used - queued
    if free > 0:
        yield Finding(Priority.MEDIUM, "经济", f"商路还有 {free} 个空位",
                      f"上限 {x.trade_capacity} 条，现在 {used} 条" + (f"，{queued} 个商人在造" if queued else "") + "。",
                      "造商人（需要「对外贸易」市政）：每条商路都持续给产出，还会沿路自动修路。")


@rule
def great_people(sit: Situation):
    x = sit.extras
    if x is None or not x.great_people:
        return
    ready = [g for g in x.great_people if g.can_recruit]
    for g in ready[:2]:
        tip = gp_tip(g.individual)
        yield Finding(Priority.HIGH, "大人物", f"可以招募{gp_cn(g.cls)}「{g.name}」",
                      f"点数 {g.points}/{g.cost}，已经够了。别人先攒够就会被抢走。" + (f"这位的本事：{tip}。" if tip else ""),
                      "打开大人物界面（屏幕右上角）点「招募」；不想要也可以「放弃」，点数保留给下一位。")
    if ready:
        return
    # 快攒够的：按剩余回合排，只提最近的一位
    close = [g for g in x.great_people if g.cost > 0 and g.points >= 0.6 * g.cost and g.turns_left is not None]
    close.sort(key=lambda g: g.turns_left)
    # 值得抢的伟人：只差一点时提醒可以花钱赞助
    star = [g for g in x.great_people if gp_star(g.individual, sit.route) and g.cost > 0 and g.points >= 0.5 * g.cost]
    if star:
        g = max(star, key=lambda g: g.points / g.cost)
        yield Finding(Priority.MEDIUM, "大人物", f"值得抢：{gp_cn(g.cls)}「{g.name}」（{g.points}/{g.cost}）",
                      f"{gp_tip(g.individual)}。" + (f"按现在的速度约 {g.turns_left} 回合攒够。" if g.turns_left else ""),
                      "金币或信仰够的话，可以在大人物界面直接「赞助」买下，免得被别人抢走。")
        return
    if close and close[0].turns_left <= 8:
        g = close[0]
        tip = GP_HOW.get(g.cls)
        yield Finding(Priority.LOW, "大人物", f"{gp_cn(g.cls)}「{g.name}」约 {g.turns_left} 回合攒够",
                      f"点数 {g.points}/{g.cost}，每回合 +{g.per_turn:.0f}。",
                      "也可以用金币或信仰提前「赞助」买下来（大人物界面）。" + (f"点数主要来自{tip}。" if tip else ""))


@rule
def strategic_stockpile(sit: Situation):
    x = sit.extras
    if x is None:
        return
    for s in x.strategic:
        name = resource_cn(s.resource)
        net = s.per_turn - s.demand
        if s.cap > 0 and s.amount >= s.cap and s.per_turn > 0:
            yield Finding(Priority.LOW, "经济", f"{name}库存满了（{s.amount}/{s.cap}）",
                          f"每回合还在 +{s.per_turn}，超过上限的部分直接浪费。",
                          f"用掉一些：造需要{name}的单位或建筑，或者在外交界面卖给 AI 换金币。")
        elif net < 0 and s.amount + net * 3 < 0:
            yield Finding(Priority.HIGH if s.demand >= 2 else Priority.MEDIUM, "军事", f"{name}快不够了",
                          f"库存 {s.amount}，每回合 +{s.per_turn}、单位维护要 -{s.demand}。"
                          "资源用完后需要它的单位战斗力会下降。",
                          f"改良更多{name}、向 AI 买，或者解散/不再造需要{name}的旧单位。")


@rule
def luxury_surplus(sit: Situation):
    x = sit.extras
    if x is None or not x.luxuries:
        return
    need = max(1, math.ceil(len(sit.cities) / 4))  # 每份奢侈品给最多 4 座城加宜居度
    extra = {r: n - need for r, n in x.luxuries.items() if n - need > 0}
    if not extra:
        return
    names = "、".join(f"{resource_cn(r)}×{n}" for r, n in sorted(extra.items(), key=lambda kv: -kv[1])[:4])
    missing = any(c.amenities < 0 for c in sit.cities)
    yield Finding(Priority.MEDIUM if missing else Priority.LOW, "外交", f"多余的奢侈品可以卖：{names}",
                  f"你有 {len(sit.cities)} 座城，每种奢侈品留 {need} 份就够，多出来的不加宜居度。",
                  "外交界面和 AI 交易：换它们没有的奢侈品（" + ("你有城市宜居度为负，优先换这个" if missing else "能多加宜居度")
                  + "），或者换每回合金币。")


@rule
def expiring_deals(sit: Situation):
    x = sit.extras
    if x is None:
        return
    soon = [d for d in x.deals if 0 <= d.turns_left <= 3 and d.kind in ("RESOURCE", "GOLD")]
    get = [d for d in soon if not d.from_me]
    if not get:
        return
    parts = []
    for d in get[:3]:
        what = resource_cn(d.resource) if d.kind == "RESOURCE" and d.resource else ("每回合金币" if d.kind == "GOLD" else "物品")
        parts.append(f"{d.partner}给你的{what}还剩 {d.turns_left} 回合")
    lux = any(d.kind == "RESOURCE" for d in get)
    yield Finding(Priority.MEDIUM, "外交", "交易快到期了",
                  "；".join(parts) + "。" + ("到期后这份奢侈品带来的宜居度会消失。" if lux else ""),
                  "到期前找对方续签（外交界面重新谈一笔），或者提前准备替代来源。")
