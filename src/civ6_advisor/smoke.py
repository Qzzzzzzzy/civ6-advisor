"""打包好以后试跑一遍：打开启动器和悬浮窗、每一页截图、连一次 GitHub、退出。

release.yml 在真的 Windows 上用打包出来的 exe 跑（设 CIV6_ADVISOR_SMOKE=存放结果的文件夹、CIV6_ADVISOR_MOCK=1）。
中间任何一步出错就不会有 ok.txt，流程随之失败。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from civ6_advisor import logsync


def run(launcher, folder: str) -> None:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)

    def shot(w, name):
        assert w.grab().save(str(out / f"{name}.png")), name

    def steps():
        yield 1000
        shot(launcher, "1-启动器")
        logsync.start("github_pat_" + "0" * 40)  # 假令牌：应该被 GitHub 拒绝，说明证书、代理、网络这一路都通
        launcher._show_logs_form(True)
        for _ in range(40):
            yield 500
            if not logsync.current.ok:
                break
        shot(launcher, "2-运行日志")
        (out / "github.txt").write_text(logsync.describe(), encoding="utf-8")
        launcher.open_overlay()
        yield 3000
        w = launcher.overlay
        for i, name in enumerate(w.TABS):
            w.set_tab(i)
            yield 400
            shot(w, f"{i + 3}-{name}")
        w.set_mini(True)
        yield 400
        shot(w, "7-精简")
        w.set_mini(False)
        w._quitting = True
        w.close()
        yield 500
        (out / "ok.txt").write_text("ok", encoding="utf-8")
        QApplication.quit()

    it = steps()

    def go():
        ms = next(it, None)
        if ms is not None:
            QTimer.singleShot(ms, go)

    go()
