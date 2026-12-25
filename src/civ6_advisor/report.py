"""把局势快照 + 规则发现渲染成给 LLM 读的中文简报。"""

from __future__ import annotations

from civ6_advisor.civs import profile_for
from civ6_advisor.game import Situation
from civ6_advisor.precise import is_builder
from civ6_advisor.rules import Finding, Priority, game_phase
from civ6_advisor.rules.rivals import rank_of, strict_fog


def header(sit: Situation) -> str:
    o = sit.overview
    lines = [
        f"# 第 {o.turn} 回合 · {o.civ_name}（{o.leader_name}）· {o.era_name or '未知时代'} · {game_phase(sit)}",
        f"难度 {o.difficulty or '?'} · 速度 {o.game_speed_name or '?'} · 分数 {o.score}",
        "",
        "## 帝国概况",
        f"- 城市 {o.num_cities} 座 · 总人口 {o.total_population} · 单位 {o.num_units} 个",
        f"- 金币 {o.gold:.0f}（{o.gold_per_turn:+.1f}/回合）· 科研 {o.science_yield:.1f} · 文化 {o.culture_yield:.1f} · 信仰 {o.faith:.0f}",
        f"- 正在研究：{o.current_research} · 正在推进：{o.current_civic}",
    ]
    if o.total_land:
        lines.append(f"- 已探索陆地约 {o.explored_land * 100 // o.total_land}%")
    if o.era_dark_threshold:
        lines.append(
            f"- 时代分 {o.era_score}（黑暗 <{o.era_dark_threshold}，黄金 ≥{o.era_golden_threshold}）"
        )
    if sit.government:
        lines.append("- 政体：" + (sit.government.government_name if sit.government.government_type else "还没有（酋邦）"))
    if sit.rivals:
        n = len(sit.rivals) + 1
        sci = rank_of(o.science_yield, [r.sci for r in sit.rivals])
        cul = rank_of(o.culture_yield, [r.cul for r in sit.rivals])
        sc = rank_of(o.score, [r.score for r in sit.rivals])
        lines.append(f"- 已相遇 {n - 1} 个文明；我方排名：分数第{sc} · 科研第{sci} · 文化第{cul}（共{n}）")
    return "\n".join(lines)


def civ_section(sit: Situation) -> str:
    """文明与领袖：游戏里读到的能力原文 + 攻略库的打法。给大模型做定制分析用。"""
    if not sit.civ:
        return ""
    c = sit.civ
    lines = [f"## 文明与领袖：{c.civ_name} · {c.leader_name}（{c.civ_type} / {c.leader_type}）"]
    lines += c.summary_lines()
    prof = profile_for(c.civ_type, c.leader_type)
    if prof:
        phase = game_phase(sit)
        lines.append(f"- 攻略倾向：{prof.focus_text}；宗教：{prof.religion}；前期目标城市数约 {prof.expand}")
        lines.append(f"- 当前阶段（{phase}）重点：{prof.phase_tip(phase)}")
        if prof.leader:
            lines.append(f"- 领袖打法：{prof.leader.name}：{prof.leader.tip}")
    else:
        lines.append("- 攻略库未收录该文明，请根据上面的能力原文判断打法")
    return "\n".join(lines)


def resources_section(sit: Situation) -> str:
    """资源改良状态（建造者和科技推荐的共同依据）。"""
    f = sit.facts
    if not f or not f.resources:
        return ""
    from civ6_advisor.facts import CLS_CN, IMPROVEMENT_CN
    from civ6_advisor.geo import describe_sit
    from civ6_advisor.names import resource_cn, type_name

    lines = ["## 领土内未改良的资源（只含看得见的）"]
    for r in f.resources[:12]:
        imp = IMPROVEMENT_CN.get(r.improvement, type_name(r.improvement, sit)) if r.improvement else "无可用改良"
        state = "现在就能改" if r.can_now else f"需要先研究 {type_name(r.prereq, sit)}"
        lines.append(f"- {resource_cn(r.resource)}（{CLS_CN.get(r.cls, '')}，{describe_sit(sit, r.x, r.y)}）→ {imp}：{state}")
    builders = sum(1 for u in sit.units if is_builder(u))
    lines.append(f"- 建造者 {builders} 个")
    return "\n".join(lines)


def city_table(sit: Situation) -> str:
    if not sit.cities:
        return "## 城市\n（无）"
    from civ6_advisor.names import production_cn
    from civ6_advisor.production import is_capital

    rows = ["## 城市", "| 城市 | 人口/住房 | 粮 | 生产力 | 宜居 | 忠诚 | 在造 |", "|---|---|---|---|---|---|---|"]
    for c in sorted(sit.cities, key=lambda c: not is_capital(c)):
        building = production_cn(c.currently_building) or "⚠️空闲"
        if c.production_turns_left and building != "⚠️空闲":
            building += f"({c.production_turns_left})"
        name = ("★" if is_capital(c) else "") + c.name
        rows.append(
            f"| {name} | {c.population}/{c.housing:.0f} | {c.food_surplus:+.1f} | {c.production:.0f} "
            f"| {c.amenities:+d} | {c.loyalty:.0f} | {building} |"
        )
    return "\n".join(rows)


def findings_block(findings: list[Finding], limit: int | None = None) -> str:
    if not findings:
        return "## 需要处理的事项\n目前没有发现明显问题。"
    shown = findings[:limit] if limit else findings
    body = "\n\n".join(f.render() for f in shown)
    more = f"\n\n（另有 {len(findings) - len(shown)} 条低优先级提示省略）" if limit and len(findings) > limit else ""
    return "## 需要处理的事项（按优先级）\n" + body + more


def victory_section(sit: Situation) -> str:
    from civ6_advisor.victory import rivals_close, routes

    rs = routes(sit)
    if not rs:
        return ""
    lines = ["## 胜利进度（我方）"] + [f"- {r.kind}：{r.pct:.0f}%（{r.state}）；下一步：{r.next}" for r in rs]
    lines += [f"- 对手 {n} 的{k}胜利已到 {p:.0f}%" for n, k, p, _ in rivals_close(sit)]
    return "\n".join(lines)


def extras_section(sit: Situation) -> str:
    """贸易、大人物、资源库存、交易（每几回合读一次）。"""
    x = sit.extras
    if x is None:
        return ""
    from civ6_advisor.extras import gp_cn
    from civ6_advisor.names import resource_cn

    lines = [f"## 贸易 / 大人物 / 资源（第 {x.turn} 回合读取）"]
    if x.trade_capacity is not None:
        act = x.trade_active if x.trade_active is not None and x.trade_active >= 0 else "?"
        lines.append(f"- 商路：{act}/{x.trade_capacity}，商人 {x.traders} 个")
    gps = sorted(x.great_people, key=lambda g: -(g.points / g.cost if g.cost else 0))[:5]
    if gps:
        lines.append("- 大人物：" + "；".join(
            f"{gp_cn(g.cls)}{g.name} {g.points}/{g.cost}" + ("（可招募）" if g.can_recruit else "") for g in gps))
    if x.strategic:
        lines.append("- 战略资源：" + "；".join(
            f"{resource_cn(s.resource)} {s.amount}/{s.cap}（+{s.per_turn} -{s.demand}）" for s in x.strategic))
    if x.luxuries:
        lines.append("- 奢侈品：" + "、".join(f"{resource_cn(r)}×{n}" for r, n in x.luxuries.items()))
    if x.deals:
        lines.append("- 交易：" + "；".join(
            f"{d.partner}{'←' if d.from_me else '→'}{resource_cn(d.resource) if d.resource else d.kind}"
            + (f"（剩 {d.turns_left} 回合）" if d.turns_left >= 0 else "") for d in x.deals[:8]))
    return "\n".join(lines) if len(lines) > 1 else ""


def hints_section(sit: Situation) -> str:
    """游戏自带顾问的推荐：给大模型当参考，它的水平一般，不必照做。"""
    h = sit.hints
    if h is None:
        return ""
    from civ6_advisor.names import production_cn, type_name

    lines = []
    if h.techs or h.civics:
        lines.append("- 科技市政：" + "、".join(type_name(t, sit) for t in h.techs[:3] + h.civics[:3]))
    for c in sit.cities:
        if h.builds.get(c.city_id):
            lines.append(f"- {c.name}生产：" + "、".join(production_cn(x) for x in h.builds[c.city_id][:3]))
    if h.settle:
        lines.append("- 城址：" + "、".join(f"({x},{y})" for x, y in h.settle[:4]))
    return "\n".join(["## 游戏自带顾问的推荐（仅供参考）", *lines]) if lines else ""


def full_brief(sit: Situation, findings: list[Finding]) -> str:
    from civ6_advisor.playstyles import brief_section
    from civ6_advisor.route import brief_section as road_section

    parts = [header(sit), civ_section(sit), road_section(sit), brief_section(sit), city_table(sit), resources_section(sit),
             extras_section(sit), hints_section(sit), victory_section(sit), findings_block(findings)]
    parts = [p for p in parts if p]
    if sit.skipped:
        parts.append("## 没读的数据\n以前读这几项时和游戏断开过，这次没读：" + "、".join(sit.skipped))
    if sit.errors:
        parts.append("## 数据缺失\n部分数据读取失败，相关分析可能不完整：\n- " + "\n- ".join(sit.errors))
    if strict_fog():
        parts.append("_（严格迷雾模式：只使用玩家在游戏里能看到的信息）_")
    return "\n\n".join(parts)


def top_moves(sit: Situation, findings: list[Finding], n: int = 5) -> str:
    """精简版：只给最重要的几件事，适合每回合快速看一眼。"""
    o = sit.overview
    urgent = [f for f in findings if f.priority <= Priority.HIGH]
    picked = (urgent or findings)[:n]
    lines = [f"# 第 {o.turn} 回合 · 本回合优先处理"]
    for i, f in enumerate(picked, 1):
        lines.append(f"{i}. {f.priority.label} {f.title}：{f.action or f.detail}")
    if not picked:
        lines.append("没有发现需要立刻处理的问题，可以按原计划推进。")
    rest = len(findings) - len(picked)
    if rest > 0:
        lines.append(f"\n（还有 {rest} 条次要建议，调用 get_situation_brief 查看完整分析）")
    return "\n".join(lines)
