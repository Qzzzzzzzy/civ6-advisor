"""眼前的仗怎么打：谁能打掉谁、远程先射谁、开拓者身边有没有危险。

伤害公式（CivFanatics「Hans Lemurson figures out the Combat Formula」）：
  伤害 = 24~36 之间的随机数 × e^(战斗力差 / 25)
受伤的单位战斗力会下降，满血差 10 点血约少 1 点。地形、河流、侧翼、政策加成读不到，所以只给大概数字。
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

from civ6_advisor.game import Situation
from civ6_advisor.geo import Plot, describe_sit, hex_distance
from civ6_advisor.names import unit_cn
from civ6_advisor.precise import hostile_ids
from civ6_advisor.rules.base import Finding, Priority, rule

SIEGE = ("CATAPULT", "TREBUCHET", "BOMBARD", "ARTILLERY")  # 攻城单位打单位很弱
ANTI_CAV = ("SPEARMAN", "PIKEMAN", "PIKE_AND_SHOT", "AT_CREW", "MODERN_AT", "HOPLITE", "IMPI")
CAV = ("HORSE", "CHARIOT", "KNIGHT", "COURSER", "CAVALRY", "CUIRASSIER", "TANK", "HELICOPTER", "ARMOR", "CART")
NAVAL = ("GALLEY", "QUADRIREME", "CARAVEL", "FRIGATE", "IRONCLAD", "PRIVATEER", "SUBMARINE", "DESTROYER", "BATTLESHIP",
         "CRUISER", "CARRIER", "LONGSHIP")
_TARGET = re.compile(r"([A-Z_0-9]+)@(-?\d+),(-?\d+)\((\d+)hp\)")


def has(kind: str, keys) -> bool:
    return any(k in kind.upper() for k in keys)


def damage(attack: float, defend: float) -> float:
    """平均伤害。"""
    return min(100.0, 30 * math.exp((attack - defend) / 25))


def effective(strength: float, hp: float) -> float:
    return strength - (100 - max(1, min(100, hp))) / 10


def blows(sit: Situation) -> dict[tuple[int, int], list]:
    """{敌人位置: [(我方单位, 平均伤害, 会挨多少, 是否远程)]}，只算这回合够得着的。"""
    at = {(t.x, t.y): t for t in sit.threats}
    out = defaultdict(list)
    for u in sit.units:
        if u.moves_remaining <= 0 or has(u.unit_type, SIEGE) or u.health < 40:  # 残血的该撤，不该再上
            continue
        for raw in u.targets or []:
            m = _TARGET.search(raw)
            if not m:
                continue
            pos = (int(m[2]), int(m[3]))
            t = at.get(pos)
            if t is None or not t.combat_strength:
                continue
            guard = effective(t.combat_strength + (10 if has(t.unit_type, ANTI_CAV) and has(u.unit_type, CAV) else 0), t.hp)
            if u.ranged_strength > 0:
                power = effective(u.ranged_strength - (17 if has(t.unit_type, NAVAL) else 0), u.health)
                out[pos].append((u, damage(power, guard), 0.0, True))
            elif u.combat_strength > 0:
                power = effective(u.combat_strength + (10 if has(u.unit_type, ANTI_CAV) and has(t.unit_type, CAV) else 0), u.health)
                out[pos].append((u, damage(power, guard), damage(guard, power), False))
    return out


def _who(sit: Situation, t) -> str:
    return ("蛮族" if t.owner_id == 63 else t.owner_name) + unit_cn(t.unit_type)


@rule
def attack_now(sit: Situation):
    """这回合能打掉谁：先远程后近战，每个单位只用一次。打不掉就只建议白打的远程。"""
    at = {(t.x, t.y): t for t in sit.threats}
    all_blows = blows(sit)
    used: set[int] = set()
    kills, pokes = [], []
    # 血少的、离城近的先处理
    order = sorted(all_blows, key=lambda p: (at[p].hp, min((hex_distance(c.x, c.y, *p) for c in sit.cities), default=9)))
    for pos in order:
        t = at[pos]
        opts = [b for b in all_blows[pos] if b[0].unit_id not in used]
        ranged = sorted((b for b in opts if b[3]), key=lambda b: -b[1])
        # 近战会挨打：打完自己要剩得下来
        melee = sorted((b for b in opts if not b[3] and b[2] < b[0].health * 0.7), key=lambda b: -b[1])
        left, plan = float(t.hp), []
        for b in ranged + melee:
            if left <= 0:
                break
            plan.append(b)
            left -= b[1] * 0.85  # 按偏低的伤害估，说能打掉就要比较有把握
        if plan and left <= 0:
            kills.append((t, plan))
            used |= {b[0].unit_id for b in plan}
    for pos in order:
        t = at[pos]
        if any(t is k[0] for k in kills):
            continue
        ranged = [b for b in all_blows[pos] if b[3] and b[0].unit_id not in used]
        if ranged:
            pokes.append((t, ranged))
            used |= {b[0].unit_id for b in ranged}

    for t, plan in kills[:3]:
        steps = "，再".join(f"{b[0].name}{'射' if b[3] else '打'}（约 -{b[1]:.0f}）" for b in plan)
        hurt = [b for b in plan if not b[3]]
        near = min((hex_distance(c.x, c.y, t.x, t.y) for c in sit.cities), default=9)
        yield Finding(Priority.HIGH if near <= 4 else Priority.MEDIUM, "军事",
                      f"这回合能打掉{_who(sit, t)}（{describe_sit(sit, t.x, t.y)}）",
                      f"它剩 {t.hp} 血、战斗力 {t.combat_strength}。"
                      + (f"{hurt[-1][0].name}自己大约会掉 {hurt[-1][2]:.0f} 血。" if hurt else "全程用远程，不会挨打。")
                      + "地形和加成没算进去，点攻击前看一眼游戏的预测条。",
                      f"{'先' if len(plan) > 1 else ''}用{steps}。",
                      plots=[Plot(t.x, t.y, "danger", _who(sit, t))] + [Plot(b[0].x, b[0].y, "unit", b[0].name) for b in plan])
    if pokes:
        what = "；".join(f"{'、'.join(b[0].name for b in bs)}射{_who(sit, t)}（约 -{sum(b[1] for b in bs):.0f}，它现在 {t.hp} 血）" for t, bs in pokes[:3])
        yield Finding(Priority.MEDIUM, "军事", "远程单位可以白打", "远程攻击不会挨反击，有射程就别闲着。", what + "。",
                      plots=[Plot(t.x, t.y, "danger", _who(sit, t)) for t, _ in pokes[:3]])


CIVILIAN = ("SETTLER", "BUILDER", "GREAT_", "TRADER", "ARCHAEOLOGIST", "NATURALIST")


def endangered(sit: Situation) -> list[tuple]:
    """身边有敌人又没有兵护着的平民单位：[(单位, 距离, 敌人)]。"""
    hostile = hostile_ids(sit)
    guards = {(u.x, u.y) for u in sit.units if u.combat_strength > 0 or u.ranged_strength > 0}
    homes = {(c.x, c.y) for c in sit.cities}
    out = []
    for u in sit.units:
        if not has(u.unit_type, CIVILIAN) or "TRADER" in u.unit_type.upper() or (u.x, u.y) in guards | homes:
            continue
        near = []
        for t in sit.threats:
            if t.owner_id not in hostile:
                continue
            d = hex_distance(u.x, u.y, t.x, t.y)
            if d <= (4 if has(t.unit_type, CAV) else 3):
                near.append((d, t))
        if near:
            out.append((u, *min(near, key=lambda n: n[0])))
    return out


@rule
def civilian_danger(sit: Situation):
    """开拓者、建造者会被直接抓走。"""
    for u, d, t in endangered(sit):
        cities = sorted(sit.cities, key=lambda c: hex_distance(u.x, u.y, c.x, c.y))
        to = f"退回{cities[0].name}（{hex_distance(u.x, u.y, cities[0].x, cities[0].y)} 格）" if cities else "往反方向走"
        settler = "SETTLER" in u.unit_type.upper()
        yield Finding(Priority.URGENT if settler or d <= 2 else Priority.HIGH, "单位",
                      f"{u.name}身边有敌人，会被抓走",
                      f"{_who(sit, t)}离它只有 {d} 格，它没有兵护着。平民单位被碰到就直接归对方。",
                      f"{to}，或者调一个战斗单位站到同一格护送。",
                      plots=[Plot(u.x, u.y, "unit", u.name), Plot(t.x, t.y, "danger", _who(sit, t))]
                      + ([Plot(cities[0].x, cities[0].y, "move", cities[0].name)] if cities else []))
