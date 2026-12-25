"""玩家点「处理好了」「先别提」之后，哪些建议先不显示。"""

from __future__ import annotations

import re

from civ6_advisor.rules import Finding, Priority

SNOOZE = 10  # 「先别提」管几回合


def key(f: Finding) -> str:
    """同一件事在不同回合标题里的数字会变（囤了 300 金 / 囤了 320 金），去掉数字再比。"""
    return f"{f.category}|{f.city_id or ''}|{re.sub(r'[0-9.+-]+', '#', f.title)}"


class Mutes:
    def __init__(self):
        self._until: dict[str, tuple[int, int]] = {}  # 建议 → (到第几回合为止不显示（不含）, 当时的紧急程度)

    def done(self, f: Finding, turn: int) -> None:
        """处理好了：这回合不再显示；下回合问题还在就会再出现。"""
        self._until[key(f)] = (turn + 1, int(f.priority))

    def snooze(self, f: Finding, turn: int) -> None:
        """先别提：紧急的事最多只藏这一回合。"""
        self._until[key(f)] = (turn + (1 if f.priority == Priority.URGENT else SNOOZE), int(f.priority))

    def is_hidden(self, f: Finding, turn: int) -> bool:
        until, prio = self._until.get(key(f), (0, 0))
        return turn < until and int(f.priority) >= prio  # 变得更紧急了就重新提醒

    def visible(self, findings: list[Finding], turn: int) -> list[Finding]:
        return [f for f in findings if not self.is_hidden(f, turn)]

    def clear(self) -> None:
        self._until.clear()
