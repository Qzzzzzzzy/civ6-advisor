"""从攻略里提炼的几条阶段性提醒：难度预期、创教选信条、外交支持怎么用。"""

from __future__ import annotations

from civ6_advisor.game import Situation
from civ6_advisor.rules.base import Finding, Priority, rule

HARD = {"皇帝": "多 1 个开拓者和额外的勇士", "Emperor": "多 1 个开拓者和额外的勇士",
        "不朽": "多 2 个开拓者和 3 个勇士", "永生": "多 2 个开拓者和 3 个勇士", "Immortal": "多 2 个开拓者和 3 个勇士",
        "神": "多 2 个开拓者和 4 个勇士", "Deity": "多 2 个开拓者和 4 个勇士"}


@rule
def difficulty_note(sit: Situation):
    o = sit.overview
    if o.turn > 8:
        return
    extra = next((v for k, v in HARD.items() if k in (o.difficulty or "")), None)
    if extra:
        yield Finding(Priority.LOW, "军事", f"{o.difficulty}难度：前期先求稳",
                      f"AI 开局{extra}，产出也有加成。前期落后是正常的，靠多铺城在中期追回来。",
                      "前 30 回合家里留 2 个兵，别抢巨石阵这类热门奇观。")


@rule
def found_religion(sit: Situation):
    if sit.overview.our_religion or not any("GREAT_PROPHET" in u.unit_type.upper() for u in sit.units):
        return
    from civ6_advisor.rules.decisions import _focus

    focus = _focus(sit)
    second = ("十字军（传教、打仗都有用）" if "宗教" in focus or "征服" in focus else "什一税（每座信教城市给金币）")
    yield Finding(Priority.HIGH, "宗教", "大预言家到了：马上创立宗教",
                  "宗教名额和信条都是先到先得，晚一回合就可能被选走。",
                  "把大预言家移到圣地上创教。第一个信条：圣地相邻加成有 3 以上选「职业道德」（变成生产力），"
                  f"否则选「合唱圣歌」（给文化）。第二个选{second}。")


@rule
def diplomatic_favor(sit: Situation):
    o = sit.overview
    top = max((r for r in sit.rivals), key=lambda r: r.diplo_vp, default=None)
    if top is not None and top.diplo_vp >= 14:
        return  # rivals.runaway_rival 会提醒去投反对票，这里就别劝人卖了
    from civ6_advisor.rules.decisions import _focus

    if o.diplomatic_favor >= 100 and "外交" not in _focus(sit) and any(
            c.has_met and not c.is_at_war for c in sit.diplomacy):
        yield Finding(Priority.LOW, "外交", f"有 {o.diplomatic_favor} 外交支持，可以卖一部分",
                      "不走外交胜利的话，外交支持放着用处不大，AI 愿意出金币买。",
                      "外交界面和关系不差的 AI 交易，留 50 左右投票用；别卖给外交胜利点最高的那家。")
