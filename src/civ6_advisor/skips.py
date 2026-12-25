"""读到一半游戏断开过的那几项，以后先不读。

以前的做法是整个切到省心模式，等于一次闪退就丢掉大半功能。其实知道是读哪一项时断的：
只跳过那一项，其余照常。玩家可以在设置页恢复；换了新版本也会自动重新尝试。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from civ6_advisor import __version__

ESSENTIAL = {"概况", "城市", "单位", "回合"}  # 少了它们就没法分析，不跳过
TWICE = {"你的操作"}  # 几秒读一次，正常退出游戏时也可能碰巧撞上，断过两次才算数


class Skips:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lost: dict[str, int] = {}  # 哪一项 → 读它时断过几次
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path else {}
            if data.get("version") == __version__:
                self.lost = {str(k): int(v) for k, v in data.get("lost", {}).items()}
        except (OSError, ValueError, AttributeError):
            pass

    @classmethod
    def default(cls) -> "Skips":
        return cls(Path(os.environ.get("CIV6_ADVISOR_HOME", Path.home() / ".civ6-advisor")) / "skips.json")

    def __contains__(self, label: str) -> bool:
        return self.lost.get(label, 0) >= (2 if label in TWICE else 1) and label not in ESSENTIAL

    def add(self, label: str) -> None:
        self.lost[label] = self.lost.get(label, 0) + 1
        self._save()

    def labels(self) -> list[str]:
        return [k for k in self.lost if k in self]

    def clear(self) -> None:
        self.lost = {}
        self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"version": __version__, "lost": self.lost}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
