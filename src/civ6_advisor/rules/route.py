"""跟着选定的胜利路线走：阶段小结、收官时每一步该做什么、世界议会、回合上限。

只在选了路线（sit.route）时才有；目标清单本身显示在「路线」页，这里只提需要马上动手的事。
"""

from __future__ import annotations

from civ6_advisor import catchup, pace, route
from civ6_advisor.game import Situation
from civ6_advisor.geo import Plot, hex_distance
from civ6_advisor.names import production_cn, type_name
from civ6_advisor.rules.base import Finding, Priority, rule
from civ6_advisor.victory import routes

CHECK = (50, 75, 100, 125, 150, 175, 200, 250, 300, 350, 400)  # 标准速度第几回合停下来看一眼


@rule
def checkpoint(sit: Situation):
    """每过一段停下来看一眼：跟不跟得上，最该补什么。"""
    if not sit.route:
        return
    k, turn = pace.speed(sit), sit.overview.turn
    if not any(0 <= turn - round(c * k) <= 1 for c in CHECK):
        return
    gs, v = pace.gauges(sit), route.view(sit)
    slow = [g for g in gs if g.slow]
    head = "、".join(f"{g.name}{g.verdict}" for g in slow) if slow else "都跟得上"
    nums = "，".join(f"{g.name} {g.now:.0f}（一般 {g.line:.0f} 左右）" for g in gs)
    g = v.next
    fix = [w for s in slow[:2] for w in catchup.reasons(sit, s.key, 2)]
    if fix:
        todo = "先补这几样：" + "；".join(dict.fromkeys(fix)) + "。"
    else:
        todo = "照现在这样继续就行。" if g is None else f"接着做：{g.line}" + (f"，还缺 {'、'.join(g.lack[:3])}" if g.lack else "") + f"。{g.goal.how}"
    yield Finding(Priority.MEDIUM if slow else Priority.LOW, "路线", f"第 {turn} 回合小结：{head}", f"{nums}。{route.eta_text(sit, v)}", todo)


def _told(sit: Situation) -> set[tuple[int, str]]:
    """空闲城市那条里已经让它造的：同一件事不说两遍。"""
    from civ6_advisor.production import plan_idle

    return {(cid, picks[0].item) for cid, (_, picks) in plan_idle(sit).items() if picks}


def _port_cities(sit: Situation) -> list:
    from civ6_advisor.production import _has_district

    return [c for c in sit.cities if _has_district(c, "DISTRICT_SPACEPORT")]


@rule
def space_race(sit: Situation):
    race = sit.race
    if sit.route != "科技" or race is None or not race.launches or sit.facts is None or not sit.cities:
        return
    techs = sit.facts.techs
    todo = [p for p in race.launches if not p.done]
    building = {(c.currently_building or "").upper() for c in sit.cities}
    ports = _port_cities(sit)
    if not ports:
        if race.launches[0].tech in techs and "DISTRICT_SPACEPORT" not in building:
            best = max(sit.cities, key=lambda c: c.production)
            if (best.city_id, "DISTRICT_SPACEPORT") in _told(sit):
                return
            yield Finding(Priority.HIGH, "路线", f"可以造宇航中心了，放在{best.name}",
                          f"太空项目全靠它。{best.name}生产力最高（{best.production:.0f}），后面几个大项目都要在这座城里做。",
                          "宇航中心只能放在平地上，丘陵不行。一开工就别停，砍树、大工程师都用在这里。", city_id=best.city_id)
        return
    free = [c for c in ports if not (c.currently_building or "").upper().startswith("PROJECT_") and "SPACEPORT" not in (c.currently_building or "").upper()]
    if todo:
        nxt = todo[0]
        name = production_cn(nxt.type)
        if nxt.tech in techs or not nxt.tech:
            if nxt.type not in building and free:
                c = max(free, key=lambda c: c.production)
                if (c.city_id, nxt.type) in _told(sit):
                    return
                yield Finding(Priority.HIGH, "路线", f"宇航中心空着：{c.name}造「{name}」",
                              f"科技胜利还差 {len(todo)} 个项目，只能一个接一个做，空一回合就晚一回合。", f"把{c.name}的生产换成「{name}」，别的先放一放。", city_id=c.city_id)
        else:
            k = route.distance(sit, nxt.tech)
            if k is not None:
                yield Finding(Priority.MEDIUM, "路线", f"下一个太空项目「{name}」要先研究「{k.name}」", f"{route.distance_text(sit, nxt.tech)}。",
                              f"科技先往这边走，现在可以研究「{type_name(k.first, sit)}」。" if k.first else "科技先往这边走。")
        if len(todo) == 1 and "EXOPLANET" in nxt.type and "TECH_OFFWORLD_MISSION" not in techs and route.distance(sit, "TECH_OFFWORLD_MISSION"):
            yield Finding(Priority.MEDIUM, "路线", f"远征出发前，先把「{type_name('TECH_OFFWORLD_MISSION', sit)}」研究好",
                          "飞船出发以后自己每回合只飞 1 光年，要飞几十回合。激光站能让它快一倍以上，但要先有这项科技。",
                          "造远征的这段时间科技就研究它。也可以趁现在再造一座宇航中心，到时候两座一起造激光站。")
        return
    if race.lasers and "TECH_OFFWORLD_MISSION" in techs:
        if free:
            yield Finding(Priority.HIGH, "路线", f"飞船在路上：{'、'.join(c.name for c in free[:3])}造激光站",
                          "每造好一座，飞船每回合多飞 1 光年，可以反复造。", "有宇航中心的城全部造激光站，别停；没有宇航中心的城出学院区项目，或者造兵守住宇航中心。",
                          city_id=free[0].city_id)
    elif race.lasers:
        yield Finding(Priority.HIGH, "路线", f"飞船在路上，快去研究「{type_name('TECH_OFFWORLD_MISSION', sit)}」",
                      f"{route.distance_text(sit, 'TECH_OFFWORLD_MISSION')}。有了它才能造激光站，让飞船飞快一倍以上。", "科技马上转过去。")


@rule
def bring_tourists(sit: Situation):
    race, x = sit.race, sit.extras
    if sit.route != "文化" or race is None or x is None or pace.std_turn(sit) < 90:
        return
    name = {r.id: r.name for r in x.victory}
    war = {c.player_id for c in sit.diplomacy if c.is_at_war}
    no_route = [name[v.id] for v in race.visitors if not v.route and name.get(v.id) and v.id not in war]
    closed = [name[v.id] for v in race.visitors if not v.open_borders and name.get(v.id) and v.id not in war]
    if no_route and x.trade_capacity and x.trade_capacity > (x.trade_active or 0) or no_route and pace.std_turn(sit) >= 140:
        yield Finding(Priority.MEDIUM, "路线", f"还没和{'、'.join(no_route[:4])}通商路", "有商路，对那个文明的旅游多 25%。",
                      "商人空下来就派去这几家。国内商路到期后也可以改派过去，每家一条就够。")
    if closed:
        yield Finding(Priority.LOW, "路线", f"{'、'.join(closed[:4])}没有向你开放边境", "对方开放边境，对它的旅游多 25%。",
                      "外交界面里要「开放边境」：关系好的直接给，不好的加点金币。30 回合到期，记得续。")
    f = sit.facts.civics if sit.facts else set()
    if sit.overview.faith >= 800 and {"CIVIC_CONSERVATION", "CIVIC_COLD_WAR"} & f:
        what = "摇滚乐队，派去国内游客最多的那个文明的奇观或剧院广场旁演出" if "CIVIC_COLD_WAR" in f else "自然学家，去魅力高的地方建国家公园"
        yield Finding(Priority.MEDIUM, "路线", f"信仰攒了 {sit.overview.faith:.0f}，该花了", "走文化胜利，信仰就是拿来换游客的，放着不涨。", f"买{what}。")


@rule
def congress(sit: Situation):
    race = sit.race
    n = race.congress(sit.overview.turn) if race else None
    if n is None or n > 2:
        return
    mine = sit.route == "外交"
    top = max((r for r in sit.extras.victory if r.id != sit.extras.me and r.name), key=lambda r: r.diplomatic, default=None) if sit.extras else None
    danger = top is not None and top.diplomatic >= 13
    when = "这回合结束就开世界议会" if n == 0 else f"世界议会还有 {n} 回合开"
    how = "每个决议都投：第一票免费，多投才花外交支持。"
    if danger:
        how += f"{top.name}已经有 {top.diplomatic} 个外交胜利点：有「外交胜利」决议时选扣分那项，目标选它，外交支持压上去。"
    elif mine:
        how += "投中结果就有外交胜利点，拿不准时选对领先者不利的那一项，AI 多半也这么投。有「外交胜利」决议就投自己加分。"
    else:
        how += "挑对自己有好处的投就行，不用纠结。"
    yield Finding(Priority.HIGH if danger and top.diplomatic >= 16 else Priority.MEDIUM if mine or danger else Priority.LOW, "外交", when,
                  f"你有 {sit.overview.diplomatic_favor} 外交支持。" + ("这两回合先别把外交支持花掉或卖掉。" if n else ""), how)


@rule
def next_capital(sit: Situation):
    race = sit.race
    if sit.route != "征服" or race is None or not race.capitals or not sit.cities or pace.std_turn(sit) < 25:
        return
    mil = {r.id: r.mil for r in sit.rivals}
    name = {c.player_id: c.civ_name for c in sit.diplomacy}
    mine = sit.facts.military if sit.facts else None

    def far(c):
        return min(hex_distance(c.x, c.y, m.x, m.y) for m in sit.cities)

    c = min(race.capitals, key=lambda c: (far(c) + (12 if mine and mil.get(c.holder, 0) > mine * 1.3 else 0)))
    home = min(sit.cities, key=lambda m: hex_distance(c.x, c.y, m.x, m.y))
    foe = mil.get(c.holder)
    power = "" if not foe or not mine else ("，军力比你弱" if foe < mine * 0.8 else "，军力和你差不多" if foe <= mine * 1.3 else "，军力比你强，先攒兵")
    war = any(d.player_id == c.holder and d.is_at_war for d in sit.diplomacy)
    yield Finding(Priority.MEDIUM, "路线", f"{'正在打' if war else '下一个目标'}：{name.get(c.holder, '')}的首都{c.name}",
                  f"离{home.name} {far(c)} 格{power}。征服胜利只要各国最初的首都，别的城可以不管。",
                  "兵和攻城单位先在边境集合好，再宣战；先打掉它城外的兵，再围城。", plots=[Plot(c.x, c.y, "threat", c.name)])


@rule
def spread_faith(sit: Situation):
    x, o = sit.extras, sit.overview
    if sit.route != "宗教" or x is None or not o.our_religion or pace.std_turn(sit) < 50:
        return
    me = next((r for r in x.victory if r.id == x.me), None)
    if me is None or me.religion < 0:
        return
    left = [r for r in x.victory if r.name and r.id != x.me and r.majority != me.religion]
    if not left:
        return
    easy = sorted(left, key=lambda r: r.religion >= 0)  # 没有自己宗教的先来
    yield Finding(Priority.MEDIUM, "路线", f"还没信你宗教的：{'、'.join(r.name for r in easy[:5])}",
                  f"已经有 {x.converted}/{x.majors} 个文明。" + (f"{easy[0].name}没有自己的宗教，最好传。" if easy[0].religion < 0 else "剩下的都有自己的宗教，要靠使徒打。"),
                  f"信仰现在 {o.faith:.0f}，全用来买传教单位，集中去一家，一座城一座城转。")


@rule
def time_limit(sit: Situation):
    """快到回合上限还赢不了：到时候按分数定胜负。"""
    limit = sit.race.last_turn if sit.race else 0
    left = limit - sit.overview.turn
    if not limit or left > 60 * pace.speed(sit) or left < 0:
        return
    e = pace.eta(sit, sit.route) if sit.route else None
    if e is not None and e.turn is not None and e.turn <= limit:
        return
    others = sorted(sit.rivals, key=lambda r: -r.score)
    ahead = [r for r in others if r.score > sit.overview.score]
    rank = f"现在你分数第 {len(ahead) + 1}" + (f"，最高的是{ahead[0].name}" if ahead else "")
    yield Finding(Priority.HIGH, "路线", f"离回合上限还有 {left} 回合，到时候分数最高的赢",
                  f"第 {limit} 回合结束还没人赢，就比分数。{rank}。",
                  "城市、人口、区域、伟人、奇观、市政都算分：把奇观和区域造完，信仰和金币都花掉，别丢城。" if not ahead else
                  f"分数落后就别等了：和{ahead[0].name}开战拿它的城，一座城一来一回差两份分；或者把能赶上的胜利冲完。")


@rule
def another_way(sit: Situation):
    """选的路走不通了，或者别的路反而更近。"""
    if not sit.route:
        return
    if not route.possible(sit, sit.route):
        alt = route.recommend(sit)
        yield Finding(Priority.HIGH, "路线", f"{sit.route}胜利走不通了，换一条路", route.ROUTES[alt].fit, f"到「路线」页换成{alt}胜利，之后的建议会跟着变。")
        return
    rs = {r.kind: r for r in routes(sit)}
    now = rs.get(sit.route)
    best = max(rs.values(), key=lambda r: r.pct, default=None)
    if now and best and best.kind != sit.route and best.pct >= 60 and best.pct >= now.pct + 25:
        yield Finding(Priority.MEDIUM, "路线", f"你离{best.kind}胜利更近（{best.pct:.0f}%）",
                      f"{best.state}。你选的{sit.route}胜利才 {now.pct:.0f}%。", f"可以到「路线」页换成{best.kind}胜利。{best.next}。")
