"""规则引擎入口：导入各规则模块完成注册，然后统一运行。"""

from __future__ import annotations

import logging

from civ6_advisor.game import Situation
from civ6_advisor.rules import (  # noqa: F401  注册规则
    chop, cities, combat, decisions, empire, eras, extras, government, guide_tips, military, playstyle, rivals, route, victory,
    wonders,
)
from civ6_advisor.rules.base import RULES, Finding, Priority, game_phase

log = logging.getLogger(__name__)

__all__ = ["analyze", "order", "Finding", "Priority", "game_phase"]

# 同样要紧的事，先说哪一类：先保命，再说决定胜负的，再是每回合的日常
RANK = {k: i for i, k in enumerate(("军事", "通知", "路线", "城市", "单位", "科技文化", "宗教", "大人物", "经济", "外交", "时代", "流派", "文明"))}


def order(f: Finding) -> tuple[int, int]:
    return int(f.priority), RANK.get(f.category, len(RANK))


def analyze(sit: Situation) -> list[Finding]:
    """跑所有规则，按优先级排序。单条规则出错不影响其他规则。"""
    out: list[Finding] = []
    for r in RULES:
        try:
            out.extend(r(sit))
        except Exception as e:  # noqa: BLE001
            log.warning("规则 %s 出错: %s", r.__name__, e, exc_info=True)
    out.sort(key=order)
    return out
