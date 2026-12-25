"""进度快慢：这局每回合的产出、现在跟不跟得上、照这样下去大约第几回合能赢。

「够用线」是一条参考线，不是高手的标准：照着它走，标准速度大约第 350 回合完成科技胜利，离第 500 回合的上限还有余量。
它是按科技树的总花费反推的，再拿一局有逐回合记录的科技胜利（civ6-mcp 第 11 局，快速第 271 回合，约等于标准第 400 回合）
对过：那局大半程在线下面，赢得也比线晚。社区说第 100 回合科技、文化各 40 以上就算不错，比这条线高。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import NamedTuple

from civ6_advisor.game import Situation


class Snap(NamedTuple):
    """某一回合的几个数。coach.Tracker 每回合记一条。"""

    turn: int
    sci: float  # 每回合科技
    cul: float  # 每回合文化
    gold: float  # 每回合金币
    cities: int
    pop: int
    score: int
    visitors: int = 0  # 来访游客
    need: int = 0  # 文化胜利要多少游客
    diplo: int = 0  # 外交胜利点
    space: int = 0  # 科技胜利点（风云变幻里是飞了多少光年）
    faith: float = 0.0  # 信仰存量


def snap(sit: Situation) -> Snap:
    o, x = sit.overview, sit.extras
    me = next((r for r in x.victory if r.id == x.me), None) if x else None
    stay = max((r.stay for r in x.victory if r.id != x.me), default=0) if x else 0
    return Snap(o.turn, round(o.science_yield, 1), round(o.culture_yield, 1), round(o.gold_per_turn, 1), len(sit.cities), o.total_population, o.score,
                me.visitors if me else 0, stay + 1 if me else 0, me.diplomatic if me else 0, me.science if me else 0, round(o.faith, 1))


def speed(sit: Situation) -> float:
    """游戏速度：标准 1，快速 0.67，史诗 1.5。"""
    return (sit.overview.speed_cost_multiplier or 100) / 100


def std_turn(sit: Situation) -> float:
    """折算成标准速度是第几回合。"""
    return sit.overview.turn / speed(sit)


TOO_FAR = 900  # 算出来比这还久，就当赢不了

# ------------------------------------------------------------------ 够用线（标准速度的回合 → 每回合多少）

LINES = {
    "sci": ((1, 2), (25, 4), (50, 8), (75, 16), (100, 28), (125, 45), (150, 70), (175, 105), (200, 150), (225, 210), (250, 290), (300, 420)),
    "cul": ((1, 1), (25, 3), (50, 8), (75, 14), (100, 24), (125, 38), (150, 58), (175, 82), (200, 110), (225, 145), (250, 185), (300, 260)),
    "cities": ((1, 1), (30, 2), (50, 3), (75, 5), (100, 6), (150, 8), (250, 9)),
}


def line(key: str, turn: float) -> float:
    """够用线在这一回合是多少。"""
    pts = LINES[key]
    if turn <= pts[0][0]:
        return pts[0][1]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if turn <= t1:
            return v0 + (v1 - v0) * (turn - t0) / (t1 - t0)
    return pts[-1][1]


@dataclass
class Gauge:
    """一项产出和够用线的比较。"""

    key: str
    name: str
    now: float
    line: float

    @property
    def ratio(self) -> float:
        base = max(1, round(self.line)) if self.key == "cities" else self.line  # 城市没有零点几座
        return self.now / base if base else 1.0

    @property
    def verdict(self) -> str:
        if self.key == "cities":
            return "够了" if self.now >= round(self.line) else f"少 {round(self.line) - round(self.now)} 座"
        r = self.ratio
        return "很快" if r >= 1.6 else "跟得上" if r >= 0.9 else "慢一点" if r >= 0.6 else "太慢了"

    @property
    def slow(self) -> bool:
        return self.now < round(self.line) if self.key == "cities" else self.ratio < 0.9


def gauges(sit: Situation) -> list[Gauge]:
    t, o = std_turn(sit), sit.overview
    return [Gauge("sci", "科技", o.science_yield, line("sci", t)), Gauge("cul", "文化", o.culture_yield, line("cul", t)),
            Gauge("cities", "城市", len(sit.cities), line("cities", t))]


def trend(hist: list, key: str, span: int = 25) -> float | None:
    """最近 span 回合，这个数平均每回合涨多少。记录太少返回 None。"""
    if not hist:
        return None
    pts = [(h.turn, float(getattr(h, key))) for h in hist if h.turn > hist[-1].turn - span]
    if len(pts) < 5 or pts[-1][0] - pts[0][0] < 8:
        return None
    mx, my = sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
    return sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)


def level(sit: Situation, key: str) -> float:
    """这局的产出是够用线的几倍：看最近十回合的平均，免得一回合的起落就让预计来回跳。"""
    k, now = speed(sit), Gauge(key, "", sit.overview.science_yield if key == "sci" else sit.overview.culture_yield, line(key, std_turn(sit))).ratio
    past = [getattr(h, key) / line(key, h.turn / k) for h in sit.history if h.turn > sit.overview.turn - 10]
    return max(0.05, min(2.0, sum((*past, now)) / (len(past) + 1)))


def turns_to_earn(sit: Situation, key: str, left: float) -> float:
    """凑够 left 点科技或文化还要几回合。产出会越来越高：按「一直保持现在这个倍数」往后推。"""
    if left <= 0:
        return 0.0
    k, by, n = speed(sit), level(sit, key), 0
    while left > 0:
        n += 1
        if n > TOO_FAR * k:
            return math.inf
        left -= line(key, (sit.overview.turn + n) / k) * by
    return float(n)


# ------------------------------------------------------------------ 什么时候能赢


@dataclass
class Eta:
    turn: int | None  # 大约第几回合赢；None = 照现在这样赢不了
    marks: list[tuple[str, int]] = field(default_factory=list)  # 路上的几个节点：(说法, 第几回合)
    slow: str = ""  # 卡在哪：科技 / 生产力 / 飞行

    @property
    def rounded(self) -> int | None:
        """越远越说不准，往整十上靠。"""
        return None if self.turn is None else int(round(self.turn / 10) * 10)


PORT = 1800  # 宇航中心的花费（标准速度）


def _space_city(sit: Situation):
    """有宇航中心的城里生产力最高的；没有就是全国生产力最高的。"""
    from civ6_advisor.production import _has_district

    have = [c for c in sit.cities if _has_district(c, "DISTRICT_SPACEPORT")]
    return max(have or sit.cities, key=lambda c: c.production, default=None), bool(have)


def science_eta(sit: Situation) -> Eta | None:
    """科技胜利：研究、造太空项目、飞过去，三段接起来。没从游戏里读到科技树就不算。"""
    race, tree, o = sit.race, sit.tree, sit.overview
    if not (race and race.launches and tree and tree.real and sit.facts) or o.science_yield <= 0:
        return None
    city, port = _space_city(sit)
    if city is None:
        return None
    k, now = speed(sit), o.turn
    ready = {t.tech_type for t in sit.tech.available_techs} if sit.tech else set()
    me = next((r for r in sit.extras.victory if r.id == sit.extras.me), None) if sit.extras else None
    trip = (me.science_need if me and me.science_need >= 20 else 50 * k) if any("EXOPLANET" in p.type for p in race.launches) else 0

    def prod(at: float) -> float:  # 那时候这座城大概有多少生产力
        return max(5.0, min(max(city.production, 150), city.production * (1 + 0.025 / k * max(0.0, at - now))))

    marks, techs, busy, study = [], [], 0.0, 0.0  # busy：宇航中心忙到什么时候；study：研究到什么时候
    if not port:
        path = tree.path(race.launches[0].tech, sit.facts.techs, ready)
        first = turns_to_earn(sit, "sci", path.left) if path else 0
        busy = now + first + PORT * k / prod(now + first)
    for p in race.launches:
        if p.done:
            continue
        techs.append(p.tech)
        path = tree.paths(techs, sit.facts.techs, ready)
        study = now + (turns_to_earn(sit, "sci", path.left) if path else 0)
        begin = max(busy, study, now)
        busy = begin + max(0, p.cost - p.progress) / prod(begin)
        marks.append((p.type, round(min(busy, 9999))))
    if any(not p.done for p in race.launches):
        flying = trip * 0.45  # 一路造激光站，大约能省一半
        end = busy + flying
    else:
        flying = max(0, trip - (me.science if me else 0))
        end = now + flying / max(1.0, trend(sit.history, "space", 8) or 1.0 + sum(p.done for p in race.lasers))
    if not math.isfinite(end) or end > TOO_FAR * k:
        return Eta(None, marks, "科技" if study > now + 200 * k else "生产力")
    slow = "飞行" if not marks else "科技" if study >= busy - 40 * k else "生产力"
    return Eta(round(end), marks, slow)


def culture_eta(sit: Situation) -> Eta | None:
    """文化胜利：来访游客追上「要的数」。两边都在涨，看最近谁涨得快。"""
    if not sit.history or sit.history[-1].need <= 1:
        return None
    h = sit.history[-1]
    up, away = trend(sit.history, "visitors"), trend(sit.history, "need")
    if up is None or away is None or h.visitors < 5:
        return None
    if h.visitors >= h.need:
        return Eta(h.turn)
    if up <= away:
        return Eta(None, slow="旅游")
    end = h.turn + (h.need - h.visitors) / (up - away)
    return Eta(round(end) if end < TOO_FAR * speed(sit) else None, slow="旅游")


def eta(sit: Situation, kind: str) -> Eta | None:
    return science_eta(sit) if kind == "科技" else culture_eta(sit) if kind == "文化" else None
