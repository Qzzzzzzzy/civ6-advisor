"""文明6军师启动器：检查环境 → 自动改好游戏设置 → 启动游戏 → 弹出悬浮窗。

运行：uv run civ6-launcher   （打包成 exe 见 build_exe.bat）
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from civ6_advisor import __version__, theme
from civ6_advisor import gameconfig as gc
from civ6_advisor.widgets import Check, HexBadge, button, hrule, label, make_icon

IS_WIN = sys.platform == "win32"

LLM_PRESETS = {
    "DeepSeek": ("https://api.deepseek.com/v1", "deepseek-flash"),
    "阿里云百炼（通义）": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "本地 Ollama": ("http://localhost:11434/v1", "qwen2.5:14b"),
    "自定义": ("", ""),
}

class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("civ6-advisor", "launcher")
        self.overlay = None
        self.setWindowTitle("文明6军师")
        self.setWindowIcon(make_icon())
        self.setObjectName("launcher")
        self.setStyleSheet(f"QWidget#launcher {{ background: {theme.GROUND}; }}" + theme.qss())
        self.setFixedWidth(480)
        self._build()
        self.refresh_checks()
        # 游戏进程状态每 5 秒刷新一次
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_checks)
        self.timer.start(5000)

    # ------------------------------------------------------------ 界面

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(HexBadge("军", 2, 40))
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("文明6军师", "turn"))
        names.addWidget(label("读取你的对局，每回合告诉你先做什么", "dim"))
        head.addLayout(names, 1)
        head.addWidget(label(f"v{__version__}", "faint", wrap=False), 0, Qt.AlignTop)
        root.addLayout(head)
        root.addSpacing(4)

        # 最常用的动作放最上面；下面一句话说明现在能不能开始
        self.btn_start = button("启动文明6和军师", "primary", on=self.start_all)
        root.addWidget(self.btn_start)
        self.ready = label("", "dim")
        root.addWidget(self.ready)
        self.msg = label("", "dim")
        self.msg.hide()
        root.addWidget(self.msg)

        root.addWidget(hrule())
        root.addWidget(label("准备情况", "section"))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(1, 1)
        root.addLayout(self.grid)
        self.auto_config = Check("启动时自动改好显示模式和 Tuner（推荐）")
        self.auto_config.setToolTip("切换为无边框全屏（看起来和全屏一样，悬浮窗才不会被盖住），并开启 Tuner（军师靠它读数据）")
        self.auto_config.setChecked(self.settings.value("auto_config", True, type=bool))
        self.auto_config.toggled.connect(lambda v: (self.settings.setValue("auto_config", v), self.refresh_checks()))
        root.addWidget(self.auto_config)

        root.addWidget(hrule())
        # AI：可选，没填过就收起来，免得新手以为必须填
        ai_head = QHBoxLayout()
        ai_head.addWidget(label("AI 军师（可选，不填也能用）", "section", wrap=False), 1)
        self.btn_ai = button("", "link", on=lambda: self._show_ai_form(self.ai_form.isHidden()))
        ai_head.addWidget(self.btn_ai)
        root.addLayout(ai_head)
        self.ai_form = QFrame()
        self.ai_form.setObjectName("panel")
        g2 = QGridLayout(self.ai_form)
        g2.setContentsMargins(12, 10, 12, 10)
        g2.setVerticalSpacing(7)
        g2.setColumnStretch(1, 1)
        self.preset = QComboBox()
        self.preset.addItems(LLM_PRESETS)
        self.base = QLineEdit(self.settings.value("llm_base", LLM_PRESETS["DeepSeek"][0]))
        self.model = QLineEdit(self.settings.value("llm_model", LLM_PRESETS["DeepSeek"][1]))
        self.key = QLineEdit(self.settings.value("llm_key", ""))
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-...")
        self.preset.setCurrentText(self.settings.value("llm_preset", "DeepSeek"))
        self.preset.currentTextChanged.connect(self._apply_preset)
        # 旧版默认的 deepseek-chat 换成现在的 deepseek-flash
        if self.model.text().strip() == "deepseek-chat" and "deepseek.com" in self.base.text():
            self.model.setText("deepseek-flash")
        for row, (name, w) in enumerate(
            [("服务", self.preset), ("API Key", self.key), ("接口地址", self.base), ("模型", self.model)]
        ):
            g2.addWidget(label(name, "dim", wrap=False), row, 0)
            g2.addWidget(w, row, 1)
        g2.addWidget(label("Key 只存在这台电脑上，问 AI 时直接发给你选的服务。费用由那个服务收。", "faint"), 4, 0, 1, 2)
        root.addWidget(self.ai_form)
        self._show_ai_form(bool(self.key.text()))

        root.addWidget(hrule())
        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_overlay = button("只打开军师", tip="游戏已经在运行时用", on=self.open_overlay)
        self.btn_restore = button("恢复原来的游戏设置", tip="把军师改过的显示模式和 Tuner 改回去", on=self.restore_settings)
        row.addWidget(self.btn_overlay, 1)
        row.addWidget(self.btn_restore, 1)
        root.addLayout(row)
        root.addWidget(label("军师只读数据，不会替你操作游戏。开着 Tuner 玩的存档拿不到 Steam 成就。", "faint"))

    def _show_ai_form(self, on: bool):
        self.ai_form.setVisible(on)
        self.btn_ai.setText("收起" if on else ("已填写，修改" if self.key.text() else "填写"))
        self.adjustSize()

    def _say(self, text: str):
        self.msg.setText(text)
        self.msg.setVisible(bool(text))
        self.adjustSize()

    def _apply_preset(self, name: str):
        base, model = LLM_PRESETS[name]
        if base:
            self.base.setText(base)
            self.model.setText(model)

    def _set_row(self, row: int, name: str, text: str, kind: str, tip: str = ""):
        """状态行只创建一次，之后只更新文字和颜色，避免刷新时闪烁。kind: ok / warn（会自动处理或不影响）/ bad"""
        if not hasattr(self, "_rows"):
            self._rows = {}
        if row not in self._rows:
            self.grid.addWidget(label(name, "dim", wrap=False), row, 0, Qt.AlignTop)
            lab = label("")
            lab.setTextFormat(Qt.RichText)
            lab.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.grid.addWidget(lab, row, 1)
            self._rows[row] = lab
        mark = {"ok": f"<span style='color:{theme.GOOD}'>✓</span> ", "warn": "",
                "bad": f"<span style='color:{theme.WARN}'>✗</span> "}[kind]
        color = {"ok": theme.TEXT, "warn": theme.DIM, "bad": theme.WARN}[kind]
        self._rows[row].setText(f"{mark}<span style='color:{color}'>{text}</span>")
        self._rows[row].setToolTip(tip)

    # ------------------------------------------------------------ 检查

    def refresh_checks(self):
        path = gc.find_appoptions()
        self.appoptions = path
        auto = self.auto_config.isChecked()
        blocked = ""
        if path:
            opts = gc.read_options(path.read_text(encoding="utf-8-sig", errors="replace"))
            mode = gc.describe_mode(opts)
            full, tuner = mode == "独占全屏", opts.get("EnableTuner") == "1"
            self._set_row(0, "显示模式", ("独占全屏，" + ("启动时会改成无边框" if auto else "悬浮窗会被盖住")) if full else mode,
                          ("warn" if auto else "bad") if full else "ok", str(path))
            self._set_row(1, "Tuner", "已开启" if tuner else "还没开，" + ("启动时会自动开" if auto else "军师读不到数据"),
                          "ok" if tuner else "warn" if auto else "bad", "军师靠它读取对局数据")
        else:
            blocked = "先正常启动一次文明6，让它生成配置文件，再回来点上面的按钮。"
            self._set_row(0, "显示模式", "没找到游戏配置文件", "bad")
            self._set_row(1, "Tuner", "没找到游戏配置文件", "bad")
        if IS_WIN:
            sdk = gc.find_sdk()
            self._set_row(2, "游戏 SDK", "已安装" if sdk else "没装：Steam 库 → 工具 → Civilization VI SDK（免费）", "ok" if sdk else "bad")
            if not sdk:
                blocked = blocked or "还差一步：在 Steam 库的「工具」里安装 Civilization VI SDK（免费）。"
        if path and not auto and (full or not tuner):
            blocked = blocked or "你关掉了自动设置：请在游戏里自己改成无边框窗口并开启 Tuner，否则军师用不了。"
        from civ6_advisor import gamedb

        data = gamedb.load()
        self._set_row(4, "资料库", f"已导出 {len(data.get('entries', []))} 条游戏资料" if data
                      else "攻略已就绪；打开 AI 后会自动导出游戏资料", "ok" if data else "warn")
        running = gc.game_running()
        self._set_row(3, "文明6", "正在运行" if running else "没在运行", "ok" if running else "warn")
        if running:
            self.ready.setText("游戏已经在运行。" + ("" if not path or opts.get("EnableTuner") == "1" else "Tuner 还没开，改完设置要重启游戏才生效。"))
            self.btn_start.setText("打开军师")
        else:
            self.btn_start.setText("启动文明6和军师")
            self.ready.setText(blocked or "都准备好了。进入对局后，建议会自动出现在屏幕右侧。")
        self.btn_restore.setEnabled(bool(path and gc.has_backup(path)))

    # ------------------------------------------------------------ 动作

    def _save_llm(self):
        self.settings.setValue("llm_preset", self.preset.currentText())
        self.settings.setValue("llm_base", self.base.text().strip())
        self.settings.setValue("llm_model", self.model.text().strip())
        self.settings.setValue("llm_key", self.key.text().strip())
        os.environ["CIV6_LLM_BASE_URL"] = self.base.text().strip()
        os.environ["CIV6_LLM_MODEL"] = self.model.text().strip()
        if self.key.text().strip():
            os.environ["CIV6_LLM_API_KEY"] = self.key.text().strip()
        else:
            os.environ.pop("CIV6_LLM_API_KEY", None)

    def start_all(self):
        self._save_llm()
        if gc.game_running():
            self.open_overlay()  # 按钮这时写的就是「打开军师」
            return

        notes = []
        if self.auto_config.isChecked() and self.appoptions:
            try:
                res = gc.apply(self.appoptions, borderless=True, tuner=True)
                notes += res.changes and ["已修改游戏设置：" + "，".join(res.changes)] or []
                notes += res.warnings
            except OSError as e:
                notes.append(f"没能修改游戏设置：{e}")
        elif self.auto_config.isChecked():
            notes.append("没找到游戏配置文件，这次无法自动设置。进游戏后在设置里开启 Tuner、选无边框窗口。")

        try:
            gc.launch_game()
            notes.append("正在通过 Steam 启动文明6…进入对局后军师会自动连上。")
        except OSError as e:
            notes.append(f"启动游戏失败：{e}（可以手动打开游戏）")
        self._say("\n".join(notes))
        self.open_overlay()

    def open_overlay(self):
        self._save_llm()
        if self.overlay is None:
            from civ6_advisor.overlay import Overlay

            self.overlay = Overlay(quit_on_close=False)
            self.overlay.closed.connect(self._overlay_closed)
        self.overlay.show()
        self.showMinimized()

    def _overlay_closed(self):
        self.overlay = None
        self.showNormal()
        self.activateWindow()

    def closeEvent(self, e):
        # 悬浮窗还在运行时，关掉启动器只是隐藏它；从托盘「退出」才结束程序
        if self.overlay is not None:
            e.ignore()
            self.hide()
            return
        super().closeEvent(e)
        QApplication.quit()

    def restore_settings(self):
        if self.appoptions and gc.restore(self.appoptions):
            self._say("已恢复原始游戏设置（下次启动游戏生效）。")
        self.refresh_checks()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("文明6军师")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft YaHei UI" if IS_WIN else "Noto Sans CJK SC", 10))
    theme.set_scale("标准")
    w = Launcher()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
