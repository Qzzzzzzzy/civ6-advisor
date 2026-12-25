"""政体：解锁了更高一级的政体却没换时提醒，并按局势推荐换哪个。

效果按风云变幻的规则写；原版的数值略有不同，但适合谁基本一致。
"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.rules.base import Finding, Priority, rule

# 类型 → (级别, 中文名, 解锁的市政, 适合谁)
GOVERNMENTS = {
    "GOVERNMENT_CHIEFDOM": (0, "酋邦", "CIVIC_CODE_OF_LAWS", ""),
    "GOVERNMENT_OLIGARCHY": (1, "寡头政体", "CIVIC_POLITICAL_PHILOSOPHY", "陆军近战和反骑兵 +4 战斗力，打仗或防守时选"),
    "GOVERNMENT_CLASSICAL_REPUBLIC": (1, "古典共和", "CIVIC_POLITICAL_PHILOSOPHY", "有区域的城 +1 住房 +1 宜居度，伟人点数 +15%，和平发展选它"),
    "GOVERNMENT_AUTOCRACY": (1, "独裁统治", "CIVIC_POLITICAL_PHILOSOPHY", "造奇观更快，首都产出加成，城少冲奇观时选"),
    "GOVERNMENT_MONARCHY": (2, "君主制", "CIVIC_DIVINE_RIGHT", "军事槽多，城墙给住房，影响力 +50%，打仗或拉城邦时选"),
    "GOVERNMENT_MERCHANT_REPUBLIC": (2, "商人共和国", "CIVIC_EXPLORATION", "造区域 +15% 生产力，有总督的城金币 +10%，经济槽和通配槽多，和平发展选它"),
    "GOVERNMENT_THEOCRACY": (2, "神权政治", "CIVIC_REFORMED_CHURCH", "信仰购买打 85 折，能用信仰买陆军，信仰多时选"),
    "GOVERNMENT_FASCISM": (3, "法西斯主义", "CIVIC_TOTALITARIANISM", "全军 +5 战斗力，造兵更快，打仗选它"),
    "GOVERNMENT_COMMUNISM": (3, "共产主义", "CIVIC_CLASS_STRUGGLE", "有总督的城按人口加生产力，还加科技，科技胜利常用"),
    "GOVERNMENT_DEMOCRACY": (3, "民主主义", "CIVIC_SUFFRAGE", "经济和外交槽多，偏和平，文化和外交胜利常用"),
    "GOVERNMENT_CORPORATE_LIBERTARIANISM": (4, "企业自由主义", "CIVIC_VENTURE_POLITICS", "按商业中心和军营加生产力，打仗选它"),
    "GOVERNMENT_DIGITAL_DEMOCRACY": (4, "数字民主", "CIVIC_DISTRIBUTED_SOVEREIGNTY", "按专业区加宜居度和文化，文化胜利选它"),
    "GOVERNMENT_SYNTHETIC_TECHNOCRACY": (4, "合成技术官僚", "CIVIC_OPTIMIZATION_IMPERATIVE", "造城市项目（包括太空项目）更快，科技胜利选它"),
}
TIER_CN = {1: "一级", 2: "二级", 3: "三级", 4: "四级"}


def score(sit: Situation, gtype: str) -> float:
    from civ6_advisor.rules.decisions import _at_war, _focus, _threatened_any

    focus = _focus(sit)
    fight = _at_war(sit) or _threatened_any(sit)
    conquest = "征服" in focus[:2]
    k = gtype.removeprefix("GOVERNMENT_")
    s = 10.0
    if k in ("OLIGARCHY", "MONARCHY", "FASCISM", "CORPORATE_LIBERTARIANISM"):
        s += (10 if conquest else 0) + (8 if fight else 0)
        if k == "MONARCHY" and "外交" in focus:
            s += 5
    elif k == "CLASSICAL_REPUBLIC":
        s += 7
    elif k == "AUTOCRACY":
        s += 9 if "奇观" in focus[:2] and len(sit.cities) <= 4 else 0
    elif k == "MERCHANT_REPUBLIC":
        s += 7
    elif k == "THEOCRACY":
        s += (12 if "宗教" in focus else 0) + (6 if sit.overview.faith >= 600 else 0)
    elif k in ("COMMUNISM", "SYNTHETIC_TECHNOCRACY"):
        s += 9 if "科技" in focus else 4
    elif k in ("DEMOCRACY", "DIGITAL_DEMOCRACY"):
        s += 6 + (5 if {"文化", "外交", "金币"} & set(focus[:2]) else 0)
    return s


def pending(sit: Situation) -> bool:
    """有更高一级的政体可以换。"""
    now, best = current_tier(sit), best_available(sit)
    return now is not None and best is not None and GOVERNMENTS[best][0] > now


def current_tier(sit: Situation) -> int | None:
    g = sit.government
    if g is None:
        return None
    return GOVERNMENTS.get(g.government_type, (0,))[0]


def best_available(sit: Situation, tier: int | None = None) -> str | None:
    """已解锁的里面级别最高、最适合的政体。"""
    if sit.facts is None or not sit.facts.civics:
        return None
    ok = [t for t, (lv, _, civic, _) in GOVERNMENTS.items() if lv > 0 and civic in sit.facts.civics]
    if tier is not None:
        ok = [t for t in ok if GOVERNMENTS[t][0] == tier]
    return max(ok, key=lambda t: (GOVERNMENTS[t][0], score(sit, t)), default=None)


@rule
def change_government(sit: Situation):
    now = current_tier(sit)
    best = best_available(sit)
    if now is None or best is None:
        return
    lv, name, _, why = GOVERNMENTS[best]
    if lv <= now:
        return
    from civ6_advisor.names import type_name

    same = [t for t in GOVERNMENTS if GOVERNMENTS[t][0] == lv and t != best and GOVERNMENTS[t][2] in sit.facts.civics]
    alts = "；".join(f"{GOVERNMENTS[t][1]}：{GOVERNMENTS[t][3]}" for t in sorted(same, key=lambda t: -score(sit, t))[:2])
    cur = sit.government.government_name if sit.government.government_type else "还没有政体"
    label = type_name(best, sit)
    label = name if label.isascii() else label
    yield Finding(Priority.HIGH, "科技文化", f"可以换成{TIER_CN[lv]}政体：{label}",
                  f"现在是{cur}。{label}：{why}。" + (f"同级的还有 {alts}。" if alts else ""),
                  "打开政府界面更换。级别越高政策槽越多；换到没用过的政体不会进入无政府状态，换完记得把政策卡插满。",
                  tag="government")
