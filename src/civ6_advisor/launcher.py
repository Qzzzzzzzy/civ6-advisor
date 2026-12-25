"""文明6军师启动器：检查环境 → 自动改好游戏设置 → 启动游戏 → 弹出悬浮窗。

运行：uv run civ6-launcher   （打包成 exe 见 build_exe.bat）
"""

from __future__ import annotations

import os
import sys
import webbrowser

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

from civ6_advisor import __version__, logsync, steplog, theme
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
        if token := self.settings.value("logs_token", ""):
            logsync.start(token)  # 上次没传完的记录现在就传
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
        self._build_logs(root)

        root.addWidget(hrule())
        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_overlay = button("只打开军师", tip="游戏已经在运行时用", on=self.open_overlay)
        self.btn_restore = button("恢复原来的游戏设置", tip="把军师改过的显示模式和 Tuner 改回去", on=self.restore_settings)
        row.addWidget(self.btn_overlay, 1)
        row.addWidget(self.btn_restore, 1)
        root.addLayout(row)
        root.addWidget(label("军师只读数据，不会替你操作游戏。开着 Tuner 玩的存档拿不到成就。", "faint"))

    def _fit(self):
        """窗口宽度固定，高度按文字换行以后的算。自带的 adjustSize 按它想要的宽度算，长句子会被切掉一截。"""
        QTimer.singleShot(0, self, lambda: self.resize(self.width(), self.layout().totalHeightForWidth(self.width())))

    def _build_logs(self, root: QVBoxLayout):
        """运行日志存到玩家自己的 GitHub：没连上时是三步说明，连上后只剩状态。"""
        head = QHBoxLayout()
        head.addWidget(label("运行日志存到我的 GitHub（可选）", "section", wrap=False), 1)
        self.btn_logs = button("", "link", on=lambda: self._show_logs_form(self.logs_form.isHidden()))
        head.addWidget(self.btn_logs)
        root.addLayout(head)
        self.logs_form = QFrame()
        self.logs_form.setObjectName("panel")
        lay = QVBoxLayout(self.logs_form)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(label("闪退或者建议不对时，翻日志就能查原因。日志存进你自己的私有仓库，别人看不到；"
                            "里面有对局数据和系统版本，不含 Key 和用户名。", "dim"))
        self.logs_steps = QWidget()
        grid = QGridLayout(self.logs_steps)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        for row, (text, fn, note) in enumerate((
            ("1. 建仓库", lambda: webbrowser.open(logsync.NEW_REPO),
             "网页已经填好，直接点最下面的 Create repository。建过就跳过这步。"),
            ("2. 生成令牌", lambda: webbrowser.open(logsync.NEW_TOKEN),
             f"Repository access 选 Only select repositories，再选中 {logsync.REPO}。拉到底点 Generate token，点复制图标。"),
            ("3. 粘贴并连上", self.connect_logs, "复制好令牌以后，回来点这个按钮。"),
        )):
            grid.addWidget(button(text, on=fn), row, 0, Qt.AlignTop)
            grid.addWidget(label(note, "faint"), row, 1)
        lay.addWidget(self.logs_steps)
        self.logs_state = label("", "dim")
        self.logs_state.hide()
        lay.addWidget(self.logs_state)
        self.btn_retry = button("再试一次", tip="仓库改好以后点这里，不用重新生成令牌", on=self.retry_logs)
        lay.addWidget(self.btn_retry, 0, Qt.AlignLeft)
        self.logs_done = QWidget()
        row = QHBoxLayout(self.logs_done)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(button("打开仓库", on=lambda: webbrowser.open(f"https://github.com/{logsync.current.repo}")))
        row.addWidget(button("断开", tip="以后不再上传。已经存进仓库的不受影响", on=self.disconnect_logs))
        row.addStretch()
        lay.addWidget(self.logs_done)
        root.addWidget(self.logs_form)
        self._show_logs_form(False)
        self.logs_timer = QTimer(self)
        self.logs_timer.timeout.connect(self._show_logs_state)
        self.logs_timer.start(700)

    def _show_logs_form(self, on: bool):
        self.logs_form.setVisible(on)
        self._show_logs_state()
        self._fit()

    def _show_logs_state(self):
        """上传在别的线程里跑，这里每隔一会儿看一眼它走到哪了。"""
        s = logsync.current
        refused = s is not None and not s.ok  # 令牌或仓库不对：三步说明还在，原因写在下面
        linked = s is not None and s.ok and bool(s.repo)
        if s is not None:
            self._logs_say(logsync.describe(), "warn" if refused else "dim")
        changed = self.logs_steps.isHidden() != linked or self.btn_retry.isHidden() == refused
        self.logs_steps.setVisible(not linked)
        self.logs_done.setVisible(linked)
        self.btn_retry.setVisible(refused)
        self.btn_logs.setText("收起" if not self.logs_form.isHidden() else "要处理" if refused else "已连上" if linked else "设置")
        if changed:
            self._fit()

    def _logs_say(self, text: str, name: str):
        self.logs_state.setVisible(bool(text))
        if self.logs_state.text() == text and self.logs_state.objectName() == name:
            return
        self.logs_state.setObjectName(name)
        self.logs_state.setText(text)
        self.logs_state.style().unpolish(self.logs_state)
        self.logs_state.style().polish(self.logs_state)
        self._fit()

    def connect_logs(self):
        token = QApplication.clipboard().text().strip()
        if not logsync.TOKEN.fullmatch(token):
            self._logs_say("剪贴板里没有令牌。在 GitHub 那一页点令牌旁边的复制图标，再回来点一次。", "warn")
            return
        self.settings.setValue("logs_token", token)
        logsync.start(token)
        QApplication.clipboard().clear()  # 令牌别留在剪贴板里
        self._show_logs_state()

    def retry_logs(self):
        logsync.start(self.settings.value("logs_token", ""))
        self._show_logs_state()

    def disconnect_logs(self):
        logsync.start("")
        self.settings.remove("logs_token")
        self._logs_say("已断开，以后不再上传。", "dim")
        self._show_logs_state()

    def _show_ai_form(self, on: bool):
        self.ai_form.setVisible(on)
        self.btn_ai.setText("收起" if on else ("已填写，修改" if self.key.text() else "填写"))
        self._fit()

    def _say(self, text: str):
        self.msg.setText(text)
        self.msg.setVisible(bool(text))
        self._fit()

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
        self.options = gc.find_all_appoptions()  # 装了两个平台的版本时有两份，排第一的是最近玩的
        path = self.options[0] if self.options else None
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
        if path and not auto and (full or not tuner):
            blocked = blocked or "你关掉了自动设置：请在游戏里自己改成无边框窗口并开启 Tuner，否则军师用不了。"
        from civ6_advisor import gamedb

        data = gamedb.load()
        self._set_row(3, "资料库", f"已导出 {len(data.get('entries', []))} 条游戏资料" if data
                      else "攻略已就绪；打开 AI 后会自动导出游戏资料", "ok" if data else "warn")
        running = gc.game_running()
        self._set_row(2, "文明6", "正在运行" if running else "没在运行", "ok" if running else "warn")
        if running:
            self.ready.setText("游戏已经在运行。" + ("" if not path or opts.get("EnableTuner") == "1" else "Tuner 还没开，改完设置要重启游戏才生效。"))
            self.btn_start.setText("打开军师")
        else:
            self.btn_start.setText("启动文明6和军师")
            self.ready.setText(blocked or "都准备好了。进入对局后，建议会自动出现在屏幕右侧。")
        self.btn_restore.setEnabled(any(gc.has_backup(p) for p in self.options))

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
        if self.auto_config.isChecked() and self.options:
            changes, warnings = {}, {}  # 当有序集合用：两个版本改的往往是同样几项，只说一遍
            for path in self.options:
                try:
                    res = gc.apply(path, borderless=True, tuner=True)
                except OSError as e:
                    warnings[f"没能修改游戏设置：{e}"] = 1
                    continue
                changes |= dict.fromkeys(res.changes)
                warnings |= dict.fromkeys(res.warnings)
            notes += ["已修改游戏设置：" + "，".join(changes)] if changes else []
            notes += warnings
        elif self.auto_config.isChecked():
            notes.append("没找到游戏配置文件，这次无法自动设置。进游戏后在设置里开启 Tuner、选无边框窗口。")

        try:
            started = gc.launch_game()
        except OSError:
            started = False
        notes.append("正在启动文明6…进入对局后军师会自动连上。" if started else
                     "没找到文明6装在哪。照平常的方式打开它就行，进入对局后军师会自动连上。")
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
        if any([gc.restore(p) for p in self.options]):  # 用列表：每一份都要恢复，不能碰到一个就停
            self._say("已恢复原始游戏设置（下次启动游戏生效）。")
        self.refresh_checks()


def main() -> None:
    steplog.capture()
    app = QApplication(sys.argv)
    app.setApplicationName("文明6军师")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Microsoft YaHei UI" if IS_WIN else "Noto Sans CJK SC", 10))
    theme.set_scale("标准")
    w = Launcher()
    w.show()
    if folder := os.environ.get("CIV6_ADVISOR_SMOKE"):
        from civ6_advisor import smoke

        smoke.run(w, folder)
    code = app.exec()
    logsync.finish()  # 窗口已经关了，在后台把最后一份记录传完
    sys.exit(code)


if __name__ == "__main__":
    main()
