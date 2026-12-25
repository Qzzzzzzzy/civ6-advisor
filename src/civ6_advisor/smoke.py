"""打包好以后试跑一遍：打开启动器和悬浮窗、每一页截图、连一次 GitHub、退出。

release.yml 在真的 Windows 上用打包出来的 exe 跑（设 CIV6_ADVISOR_SMOKE=存放结果的文件夹、CIV6_ADVISOR_MOCK=1）。
中间任何一步出错就不会有 ok.txt，流程随之失败。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from civ6_advisor import logsync
from civ6_advisor.widgets import ElideLabel


def cut_texts(w) -> list[str]:
    """窗口里哪些文字没地方显示全，被切掉了一截。换了系统字体最容易出这种问题。"""
    out = []
    for x in [*w.findChildren(QLabel), *w.findChildren(QPushButton)]:
        if not x.isVisible() or not x.text() or isinstance(x, ElideLabel):
            continue
        wraps = isinstance(x, QLabel) and x.wordWrap()
        need = x.heightForWidth(x.width()) if wraps else x.minimumSizeHint().height()
        if x.height() + 2 < need or (not wraps and x.width() + 2 < x.minimumSizeHint().width()):
            out.append(f"{x.text()[:24]!r} 高 {x.height()}/{need} 宽 {x.width()}/{x.minimumSizeHint().width()}")
    return out


def run(launcher, folder: str) -> None:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    cut: list[str] = []

    def shot(w, name):
        assert w.grab().save(str(out / f"{name}.png")), name
        cut.extend(f"{name}：{t}" for t in cut_texts(w))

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
        shot(w, f"{len(w.TABS) + 3}-精简")
        w.set_mini(False)
        w._quitting = True
        w.close()
        yield 500
        (out / "cut.txt").write_text("\n".join(cut) or "没有文字被切掉", encoding="utf-8")
        assert not cut, cut
        (out / "ok.txt").write_text("ok", encoding="utf-8")
        QApplication.quit()

    it = steps()

    def go():
        ms = next(it, None)
        if ms is not None:
            QTimer.singleShot(ms, go)

    go()
