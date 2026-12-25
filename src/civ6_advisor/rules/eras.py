"""时代：时代分怎么补、怎么不浪费，着力点选哪个，黄金时代怎么用。

依据（都是社区资料，见 knowledge/topics/eras.md）：
- 门槛按"换时代那一刻的分数"重新算，所以超过黄金门槛的分不会带到下个时代；
- 黑暗时代之后直接进黄金时代 = 英雄时代，能选 3 个着力点。
"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.rules.base import Finding, Priority, rule

# 类型名里的关键字 → (中文名, 黄金时代要点)
DED = {
    "INFRASTRUCTURE": ("雄伟壮丽", "能用信仰买开拓者和建造者，买这两样便宜 30%，建造者移动力 +2"),
    "SCIENTIFIC": ("自由探究", "尤里卡多给 10%，商业中心和港口的金币相邻加成同时给科技"),
    "RELIGIOUS": ("福音派教徒的出走", "传教士、使徒移动力 +2、次数 +2，每回合 +4 大预言家点数"),
    "CULTURAL": ("笔、画笔和声音", "鼓舞多给 10%，每个专业区 +1 文化"),
    "EXPLORATION": ("此处有龙", "海军移动力 +2，新大陆的新城开局多 3 人口、忠诚度 +2"),
    "ECONOMIC": ("改革铸币", "商人不会被掠夺，国际商路按对方专业区多给金币"),
    "MILITARY": ("拿起武器！", "造军事单位 +15%，宣战惩罚更小"),
}


def ded_name(t: str) -> str:
    return next((v[0] for k, v in DED.items() if k in t.upper()), "")


def golden(sit: Situation) -> bool:
    return bool(sit.extras and sit.extras.age in ("GOLDEN", "HEROIC"))


def _score(sit: Situation, t: str, is_golden: bool) -> tuple[float, str]:
    """给一个着力点打分，返回 (分数, 为什么)。"""
    o, t = sit.overview, t.upper()
    focus: tuple = ()
    if sit.civ:
        from civ6_advisor.civs import profile_for

        prof = profile_for(sit.civ.civ_type, sit.civ.leader_type)
        focus = tuple(prof.focus) if prof else ()
    n = len(sit.cities)
    if is_golden:
        if "INFRASTRUCTURE" in t:
            s = 30 + min(20, o.faith / 20) + (12 if n < 8 else 0)
            return s, f"你有 {o.faith:.0f} 信仰、{n} 座城，正好用信仰买开拓者和建造者扩张" if o.faith >= 80 else "扩张最快的选择，记得多攒信仰"
        if "SCIENTIFIC" in t:
            return 28 + (12 if "科技" in focus or "金币" in focus or "海洋" in focus else 0), "适合商业中心、港口多的科技路线"
        if "CULTURAL" in t:
            d = sit.extras.districts_done if sit.extras else 0
            return 18 + min(18, 2 * d) + (10 if "文化" in focus else 0), f"你有 {d} 个专业区，每个都 +1 文化"
        if "RELIGIOUS" in t:
            return (36 if o.our_religion and "宗教" in focus else 8), "你已经有宗教，传教更快" if o.our_religion else "没有宗教就用不上"
        if "EXPLORATION" in t:
            return 24 if "海洋" in focus else 8, "适合跨海扩张"
        if "ECONOMIC" in t:
            return 18, "国际商路多时才划算"
        if "MILITARY" in t:
            return 30 if "征服" in focus else 8, "适合打仗的时候"
        return 5, ""
    # 普通/黑暗时代：着力点是"做什么能加时代分"，挑最容易做到的
    if "INFRASTRUCTURE" in t:
        return 30 + min(10, n), "每建成一个专业区 +1 时代分，正常发展就能拿"
    if "SCIENTIFIC" in t:
        return 27, "触发尤里卡、造科技建筑就加分"
    if "CULTURAL" in t:
        return 24, "触发鼓舞、造文化建筑就加分"
    if "ECONOMIC" in t:
        return 20, "完成商路加分"
    if "RELIGIOUS" in t:
        return (22 if o.our_religion else 2), "第一次让城市改信你的宗教就加分"
    if "INDUSTRIAL" in t:
        return 25, "造工业时代以后的建筑就加分"
    return 8, ""


@rule
def choose_dedication(sit: Situation):
    x = sit.extras
    if x is None or not x.ded_choices or x.ded_allowed <= len(x.ded_active):
        return
    g = golden(sit)
    left = x.ded_allowed - len(x.ded_active)
    ranked = sorted(((*_score(sit, d.type, g), d) for d in x.ded_choices), key=lambda r: -r[0])[: max(left, 2)]
    if not ranked:
        return

    def name(d):
        return d.name or ded_name(d.type) or d.type.removeprefix("COMMEMORATION_").title()

    top = ranked[:left]
    rest = ranked[left:]
    word = {"GOLDEN": "黄金时代", "HEROIC": "英雄时代", "DARK": "黑暗时代"}.get(x.age, "新时代")
    yield Finding(Priority.HIGH, "时代", f"着力点选：{'、'.join(name(d) for _s, _w, d in top)}",
                  f"现在是{word}，还能选 {left} 个着力点。" + "；".join(f"{name(d)}：{w}" for _s, w, d in top if w) + "。",
                  "在时代界面选择，选了之后这个时代都不能换。"
                  + (f"备选：{name(rest[0][2])}（{rest[0][1]}）。" if rest and rest[0][1] else ""))


@rule
def monumentality(sit: Situation):
    """黄金时代 + 雄伟壮丽：信仰拿去买开拓者/建造者。"""
    x, o = sit.extras, sit.overview
    if x is None or not golden(sit) or not any("INFRASTRUCTURE" in t for t in x.ded_active):
        return
    mult = (o.speed_cost_multiplier or 100) / 100
    if o.faith < 150 * mult:
        return
    from civ6_advisor.production import empire_status

    st = empire_status(sit)
    going = len(sit.cities) + st["settlers"] + st["settlers_queued"]
    what = "开拓者" if going < max(st["target"], 8) else "建造者"
    yield Finding(Priority.HIGH, "时代", f"有 {o.faith:.0f} 信仰：直接买{what}",
                  "「雄伟壮丽」黄金时代里，开拓者和建造者能用信仰买，还便宜 30%。时代结束这个机会就没了。",
                  f"在城市的购买界面切到信仰，买{what}。" + ("首都等产能高的城继续造区域，两边不耽误。" if what == "开拓者" else ""))


def quick_points(sit: Situation) -> list[tuple[int, str]]:
    """眼下就能做、有把握的加分办法：(大约几分, 做什么)。分值来自 CivFanatics 时代分帖和历史时刻表。"""
    tips: list[tuple[int, str]] = []
    era = (sit.overview.era_name or "")
    late = not any(k in era for k in ("远古", "古典", "Ancient", "Classical", "ANCIENT", "CLASSICAL")) and bool(era)
    camps = any(t.owner_id == 63 for t in sit.threats)
    if camps and not late:
        tips.append((3, "清掉离你的城 6 格以内的蛮族营地（+3，远一点的 +2）"))
    p = sit.pantheon
    if p is not None and not p.has_pantheon and sit.overview.faith >= 10:
        tips.append((2, "选万神殿（约 +2）"))
    e = sit.envoys
    if e and e.tokens_available > 0:
        tips.append((2, f"派出手里的 {e.tokens_available} 个使者，争取当上一个城邦的宗主（+2，全世界第一个 +3）"))
    x = sit.extras
    if x and any(g.can_recruit for g in x.great_people):
        tips.append((2, "招募已经攒够的伟人（约 +2）"))
    high = [(d, s[0]) for d, s in sit.district_spots.values() if s and s[0].total_adjacency >= 3]
    if high:
        from civ6_advisor.names import production_cn

        tips.append((3, f"{production_cn(high[0][0])}放在相邻加成 ≥3 的格子，第一次建成有 +3"))
    if sit.settle_spots:
        tips.append((2, "开拓者落在新大陆、自然奇观 2 格内（+2～3）或沙漠/冻土（+1）也有分"))
    if sit.civ and any(a.source == "UNIT" for a in getattr(sit.civ, "abilities", [])):
        tips.append((4, "第一次造出本文明的特色单位（+4）"))
    if any("SCOUT" in u.unit_type.upper() for u in sit.units):
        tips.append((1, "侦察兵继续探路：遇见新文明 +1，第一个发现自然奇观 +3"))
    tips.sort(key=lambda t: -t[0])
    return tips


@rule
def era_score(sit: Situation):
    o = sit.overview
    dark, gold, cur = o.era_dark_threshold, o.era_golden_threshold, o.era_score
    if not dark or o.turn < 10:  # 原版没有时代分；刚开局谈这个太早
        return
    left = sit.extras.countdown_at(o.turn) if sit.extras else None
    when = f"，还有约 {left} 回合换时代" if left is not None else ""
    urgent = left is not None and left <= 10
    in_dark = bool(sit.extras and sit.extras.age == "DARK")
    do = "现在能做的：" + "；".join(t for _p, t in quick_points(sit)[:4]) + "。"
    if do == "现在能做的：。":
        do = "造奇观（+4）、招募伟人（约 +2）、第一次在新大陆建城（+2）都有分。"
    if gold and cur >= gold:
        # 已经稳进黄金：多出来的分不会带到下个时代
        if urgent:
            yield Finding(Priority.LOW, "时代", f"黄金时代稳了（{cur}/{gold}），能拖的加分先留着",
                          f"门槛是按换时代那一刻的分数重新算的，多出来的分不会带过去{when}。",
                          "快完成的奇观、准备招的伟人、第一个特色单位，如果不耽误事，换时代之后再完成，能算进下个时代。")
        return
    gap_g = (gold - cur) if gold else 99
    if gap_g <= (8 if urgent else 4):
        yield Finding(Priority.HIGH if urgent else Priority.MEDIUM, "时代",
                      f"再拿 {gap_g} 分就进{'英雄' if in_dark else '黄金'}时代",
                      f"现在 {cur}，需要 {gold}{when}。"
                      + ("从黑暗时代直接跳到黄金就是英雄时代，能选 3 个着力点。" if in_dark else "黄金时代城市忠诚度更稳，还能选一个强力着力点。"),
                      do)
    elif cur < dark:
        yield Finding(Priority.HIGH if urgent else Priority.MEDIUM if left is not None or o.turn >= 30 else Priority.LOW, "时代",
                      f"还差 {dark - cur} 分才能避开黑暗时代",
                      f"现在 {cur}，至少要 {dark}{when}。黑暗时代城市忠诚度压力会变差，边境小城容易叛变。"
                      + ("实在来不及也别慌：下个时代门槛会降低，更容易拿英雄时代。" if urgent else ""),
                      do)
