"""透明悬浮窗：置顶浮在游戏上方，每回合自动刷新军师建议。

运行：uv run civ6-overlay      （演示数据：设置 CIV6_ADVISOR_MOCK=1）

操作：
  - 按住窗口任意位置拖动；右下角拉伸
  - 点一条建议展开原因；「看位置」把游戏镜头移过去；「处理好了」「先别提」让它不再出现
  - 「精简」收成一条，只显示最要紧的一件事
  - 设置页和右下角托盘图标：字号、透明度、小课堂、省心模式、鼠标穿透、退出等

快捷键（Windows 全局热键，游戏里也能用）：
  Ctrl+Shift+F1  切换鼠标穿透（穿透时点击会落到游戏上）
  Ctrl+Shift+F2  显示 / 隐藏
  Ctrl+Shift+F3  问 AI 军师

注意：文明6 需要「无边框窗口」或「窗口化」，独占全屏下任何悬浮窗都会被盖住（启动器会自动设置）。
"""

from __future__ import annotations

import os
import re
import sys
import time
import webbrowser
from concurrent.futures import CancelledError

from PySide6.QtCore import QMetaObject, QObject, QPoint, QSettings, QSize, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QScrollArea,
    QSizeGrip,
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from civ6_advisor import autoask, coach, gameconfig, gamenames, guide, llm, logsync, report, route, runlog, steplog, teach, theme
from civ6_advisor.kb import ensure_game_kb, get_kb
from civ6_advisor.game import READ_ONLY_METHODS, ReadOnlyGame, Situation, collect_situation, refresh_parts
from civ6_advisor.geo import Plot
from civ6_advisor.guard import CoreBusy, TurnBusy
from civ6_advisor.highlight import Highlighter, focus_plot
from civ6_advisor.link import GameSlow, LuaError, NotCiv
from civ6_advisor.loopthread import LoopThread
from civ6_advisor.mute import Mutes, key
from civ6_advisor.names import localize
from civ6_advisor.production import city_overview, empire_status
from civ6_advisor.pages import GuidePage, RoadPage
from civ6_advisor.playstyles import playstyle_for
from civ6_advisor.research import tracks
from civ6_advisor.rules import Finding, Priority, analyze, game_phase, order
from civ6_advisor.single import LinkTaken
from civ6_advisor.skips import ESSENTIAL, Skips
from civ6_advisor.widgets import (
    AdviceRow, Check, CityRow, ClickFrame, DragMixin, ElideLabel, HexBadge, LinkRow, TrackStrip, CATEGORY_CHAR, button, clear_layout,
    hrule, label, make_icon, rounded, scroll_page,
)

IS_WIN = sys.platform == "win32"
MOCK = os.environ.get("CIV6_ADVISOR_MOCK") == "1"
if MOCK:
    from civ6_advisor.mock import demo_tracker
POLL_SECONDS = 3.0
SOON_SECONDS = 1.0  # 刚轮到玩家、或者玩家刚动了手时，看得勤一点
NEW_TURN_SETTLE = 3.0  # 轮到玩家后稳定几秒再读取
IDLE_SETTLE = 2.0  # 游戏能告诉我们它忙不忙时，不忙了再稳定这么久就够
SETTLE_MAX = 12.0  # 一直说自己在忙，也不能无限等
FIRST_CONNECT_SETTLE = 8.0  # 刚进对局等几秒再开始读取
SYNC_GAP = 6.0  # 两次重读之间至少隔这么久
MAX_FAILS = 3  # 同一回合读错几次就不再自动重试
CRASH_SETTLE = 15.0  # 断开后等几秒再查是不是崩溃：系统记下来要一点时间
MAX_FIRST = 5  # 「先做这些」一次最多列几条
NOTICE_SECONDS = 8  # 操作反馈在状态栏停留多久
AUTO_MARK_TOP = 5  # 新回合自动在地图上标出前几条建议的格子

# ------------------------------------------------------------------ 后台：读游戏 + 地图标记


class GameWorker(QObject):
    """在独立线程里跑：轮询回合、采集分析、执行地图标记。游戏只允许一个连接，全部走这里。"""

    updated = Signal(object, object)  # Situation, list[Finding]
    status = Signal(str)  # 连接状态，每几秒刷新
    notice = Signal(str)  # 操作反馈，停留几秒
    skips_changed = Signal(object)  # 哪几项因为断开过而不读了
    kb_ready = Signal()  # 从游戏里导出了资料库

    def __init__(self):
        super().__init__()
        self._io: LoopThread | None = None
        self._game: ReadOnlyGame | None = None
        self._timer: QTimer | None = None
        self._stopping = False
        self._force = False
        self._last_turn: int | None = None
        self._epoch = 0
        self._ready_since = 0.0  # 连上并确认已在对局里的时间
        self._pending_turn: int | None = None  # 新回合先等游戏处理完再读
        self._pending_since = self._pending_first = 0.0
        self._fails = 0  # 这一回合连续读错了几次
        self._last_read = 0.0
        self._sync: dict | None = None  # 上次读完时玩家的操作指纹
        self._sync_seen: dict | None = None  # 指纹变了，等玩家停手
        self.auto_mark = False  # 地图插旗默认关闭：改地图标记有让游戏崩溃的风险
        self._placed = False  # 本次运行插过旗才需要清理
        self.want_kb = False  # 只有开了 AI 军师才导出游戏资料库（给 AI 用）
        self._kb_checked = False
        self._kb_force = False
        self._names_checked = False  # 游戏里的名字每次运行核对一次
        self.playstyle: str | None = None  # 开启的流派 id
        self._last_sit: Situation | None = None
        self.lite = False  # 省心模式：只读最基本的数据，降低游戏崩溃风险
        self.tracker = demo_tracker() if MOCK else coach.Tracker.default()  # 跨回合的新手失误统计 + 复盘
        self.ai_on = False
        self.record: runlog.RunLog | None = None  # 这次运行的完整记录
        self._findings: list[Finding] = []
        self._lost_during = ""  # 断开时正在读哪一项
        self._loss_due = 0.0  # 到这个时间去查断开的原因

    # ---------------- 开始、停下

    @Slot()
    def start(self):
        if not MOCK:
            gamenames.load()  # 上次从游戏里读到的名字
        self._io = LoopThread()
        self._timer = QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(int(POLL_SECONDS * 1000))
        self._tick()

    def abort(self):
        """界面线程调用：打断正在进行的读取，好让 stop 尽快轮到。"""
        self._stopping = True
        if self._io:
            self._io.cancel()

    @Slot()
    def stop(self):
        """好好告别：清掉插过的旗，把连接正常关上。突然掐断连接可能让游戏跟着崩溃。"""
        self._stopping = True
        if self._timer:
            self._timer.stop()
        if self._game is not None and not MOCK:
            try:
                if self._placed:
                    self._run(Highlighter(self._game.conn).clear(fix_gray=True))
            except Exception:  # noqa: BLE001
                pass
            try:
                self._run(self._game.close())
            except Exception:  # noqa: BLE001
                pass
        if self._loss_due:
            self._explain_loss()
        steplog.note("军师退出")
        self.save_record(state=runlog.QUIT)
        if self._io:
            self._io.close()
            self._io = None

    def _run(self, coro):
        if self._io is None:  # 已经退出了
            coro.close()
            raise CancelledError
        return self._io.run(coro)

    # ---------------- 运行记录

    def info(self) -> dict[str, str]:
        """设置和连接情况，写进诊断报告和运行记录。界面线程也会调用。"""
        def on(v):
            return "开" if v else "关"

        out = {"AI 军师": on(self.ai_on), "省心模式": on(self.lite), "地图插旗": on(self.auto_mark), "流派": self.playstyle or "没开"}
        s = self._last_sit
        if s is not None and s.route:
            out["胜利路线"] = s.route + ("（军师挑的）" if s.route_auto else "（玩家选的）")
            out["每十回合的科技/文化/城市/人口"] = "，".join(
                f"{h.turn}={h.sci:.0f}/{h.cul:.0f}/{h.cities}/{h.pop}" for h in s.history if h.turn % 10 == 0 or h is s.history[-1])
        try:
            path = gameconfig.find_appoptions()
            opts = gameconfig.read_options(path.read_text(encoding="utf-8", errors="replace")) if path else {}
            out["游戏设置"] = (f"{path.parent.name}：{gameconfig.describe_mode(opts)}，Tuner {on(opts.get('EnableTuner') == '1')}"
                           if path else "没找到 AppOptions.txt")
        except OSError as e:
            out["游戏设置"] = f"读不了：{e}"
        return out | (self._game.describe() if self._game is not None else {})

    @Slot()
    def save_record(self, state: str = runlog.RUNNING, now: bool = True):
        """把到现在为止的情况存成一份记录，开了自动上传就传上去。"""
        if self.record is None:
            return
        try:
            if self.record.save(self.info(), self._game, self._last_sit, self._findings, state):
                logsync.push(now)
        except Exception as e:  # noqa: BLE001  记录存不了不能影响正事
            steplog.note(f"没能保存运行记录 {type(e).__name__}: {str(e)[:160]}")

    def _explain_loss(self):
        self._loss_due = 0.0
        if self.record is not None:
            self.record.after_loss(self._lost_during)
        self._lost_during = ""

    # ---------------- 界面来的请求

    @Slot()
    def rebuild_kb(self):
        self._kb_force = True
        self._kb_checked = False
        if MOCK:
            self.notice.emit("演示模式：资料库只有攻略库，连上游戏后才能导出游戏数据")
            return
        self._tick()

    def _ensure_kb(self, sit: Situation):
        if self._kb_checked or MOCK or self._game is None:
            return
        self._kb_checked = True
        civ = sit.civ.civ_type if sit.civ else None
        try:
            with steplog.step("导出资料库"):
                kb, rebuilt = self._run(ensure_game_kb(
                    self._game.conn, civ, force=self._kb_force,
                    progress=lambda t: self.notice.emit(f"正在建立本地资料库：{t}…（首次约 10-30 秒）")))
            self._kb_force = False
            if rebuilt:
                self.notice.emit("游戏资料读好了，百科里能搜单位、建筑和政策的原文了")
            self.kb_ready.emit()
        except (TurnBusy, GameSlow):
            self._kb_checked = False  # 没导完就结束回合了：下次再来
        except CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            self.notice.emit(f"资料库建立失败：{str(e)[:50]}（只用攻略库）")

    @Slot()
    def clear_marks(self):
        if MOCK or self._game is None:
            return
        try:
            with steplog.step("清除地图标记"):
                self._run(Highlighter(self._game.conn).clear(fix_gray=True))
            self._placed = False
            self.notice.emit("已清除地图标记")
        except Exception as e:  # noqa: BLE001
            self.notice.emit(f"没能清除地图标记：{str(e)[:50]}")

    @Slot(object)
    def set_playstyle(self, pid):
        """开启/取消流派：用上一次读到的局势立刻重新分析，不用等下回合。"""
        self.playstyle = pid or None
        if self._last_sit is not None:
            self._emit(self._last_sit)

    @Slot(object)
    def set_route(self, kind):
        """玩家选了胜利路线（None = 让军师挑）：立刻按新路线重出一遍建议。"""
        self.tracker.set_route(kind)
        if self._last_sit is not None:
            self._emit(self._last_sit)

    @Slot()
    def refresh(self):
        self._force = True
        self._tick()

    @Slot(bool)
    def set_want_kb(self, on: bool):
        self.want_kb = on
        if on and self._last_sit is not None and not MOCK and self._game is not None:
            self._ensure_kb(self._last_sit)

    @Slot(bool)
    def set_lite(self, on: bool):
        self.lite = on

    @Slot()
    def restore_skips(self):
        """玩家在设置页点了「恢复」：以前断开过的那几项重新读。"""
        (self._game.skips if self._game else Skips.default()).clear()
        self.skips_changed.emit([])
        self.refresh()

    @Slot(bool)
    def set_auto_mark(self, on: bool):
        self.auto_mark = on
        if not on and self._placed:
            self._mark([], look=False)

    @Slot(object)
    def focus(self, plots: list[Plot]):
        """点击建议：镜头移过去；开了「地图插旗」才插标记和飘字。"""
        if self.auto_mark:
            self._mark(plots, look=True, labels=True)
            return
        fp = focus_plot(plots)
        if fp is None:
            return
        if MOCK:
            self.notice.emit(f"演示模式：镜头移到 ({fp.x},{fp.y})")
            return
        if self._game is None:
            return
        try:
            with steplog.step("移动镜头"):
                self._run(Highlighter(self._game.conn).look(fp))
        except TurnBusy:
            self.notice.emit("现在不是你的回合，等轮到你再看位置")
        except Exception as e:  # noqa: BLE001
            self.notice.emit(f"移动镜头失败：{str(e)[:50]}")

    def _mark(self, plots: list[Plot], look: bool, labels: bool = False):
        if MOCK:
            fp = focus_plot(plots)
            if plots:
                self.notice.emit(f"演示模式：会标出 {len(plots)} 个格子" + (f"，镜头移到 ({fp.x},{fp.y})" if look and fp else ""))
            return
        if self._game is None:
            return
        try:
            with steplog.step("地图标记"):
                res = self._run(Highlighter(self._game.conn).show(plots, look=look, labels=labels))
            self._placed = bool(plots)
            if look and "pins:0" in res and "look" in res:
                self.notice.emit("镜头已移动（这个版本没能插地图标记）")
        except Exception as e:  # noqa: BLE001
            self.notice.emit(f"地图标记失败：{str(e)[:50]}")

    # ---------------- 轮询

    def _soon(self, on: bool = True):
        if self._timer:
            ms = int((SOON_SECONDS if on else POLL_SECONDS) * 1000)
            if self._timer.interval() != ms:
                self._timer.setInterval(ms)

    def _tick(self):
        if self._stopping:
            return
        soon = False
        try:
            soon = bool(self._step())
        except CancelledError:
            return
        except CoreBusy as e:
            self._pending_turn = None
            self.status.emit(str(e))
        except TurnBusy:
            # 玩家在读取途中点了「下一回合」：这次作废，轮到玩家时会重新读
            self._pending_turn = None
            self.status.emit("回合结束了，等下次轮到你再读")
        except GameSlow as e:
            self.status.emit(str(e))  # 连接留着，下次接着等
        except (LinkTaken, NotCiv) as e:
            self._lost()
            self.status.emit(f"未连接：{e}")
        except ConnectionError:
            self._lost()
            self.status.emit("未连接文明6（需进入对局并开启 Tuner）")
        except Exception as e:  # noqa: BLE001
            self._fails += 1
            why = f"读取出错（第 {self._fails} 次）：{type(e).__name__}: {str(e)[:160]}｜{steplog.where(e.__traceback__)}"
            steplog.note(why)
            if self.record is not None:
                self.record.trouble(why)
                self.save_record()
            self.status.emit(f"读取出错：{str(e)[:60]}")
        finally:
            self._force = False
            if self._game is not None and not MOCK:
                self._tell_losses()
            if self._loss_due and time.time() >= self._loss_due:
                self._explain_loss()
                self.save_record()
            self._soon(soon)

    def _lost(self):
        if self._last_turn is not None:  # 在对局里断开的，不是一直没连上
            self._loss_due = time.time() + CRASH_SETTLE
        self._last_turn = self._pending_turn = None
        self._ready_since = 0.0
        self._kb_checked = False
        self._sync = self._sync_seen = None

    def _tell_losses(self):
        new = self._game.note_losses()
        if new:
            self._lost_during = "、".join(new)
            self._loss_due = self._loss_due or time.time() + CRASH_SETTLE  # 第一回合还没读完就断开也算
        shown = [x for x in new if x in self._game.skips]
        if shown:
            self.notice.emit(f"读「{'、'.join(shown)}」时和游戏断开了，以后先不读它。设置页可以恢复")
        if new:
            self.skips_changed.emit(self._game.skips.labels())

    def _step(self) -> bool:
        """轮询一次。返回 True 表示马上还有事，下次早点来看。"""
        if MOCK:
            from civ6_advisor.mock import mock_situation

            if self._last_turn is None or self._force:
                self._emit(mock_situation())
            self.status.emit("演示模式")
            return False
        if self._game is None:
            self._game = ReadOnlyGame(os.environ.get("CIV6_HOST", "127.0.0.1"), int(os.environ.get("CIV6_PORT", "4318")))
            if self._game.skips.labels():
                self.skips_changed.emit(self._game.skips.labels())
        now = time.time()
        t = self._run(self._game.tick())  # 只问第几回合、是不是轮到玩家，几乎没有开销
        if t is None:
            self._ready_since = 0.0
            self._last_turn = None  # 再进来时可能是另一个存档，哪怕回合数一样也要重读
            self.status.emit("等待进入对局…")
            return False
        if self._game.epoch != self._epoch:  # 没回主菜单，直接读了另一个存档
            self._epoch, self._last_turn = self._game.epoch, None
        # 刚进对局时界面可能还没加载完（加载画面、"开始游戏"按钮）：稳定几秒后才开始读
        if not self._ready_since:
            self._ready_since = now
        if now - self._ready_since < FIRST_CONNECT_SETTLE:
            self.status.emit("已进入对局，稍等几秒再读取…")
            return False
        if not t.mine:
            self._pending_turn = None
            self.status.emit(f"第 {t.turn} 回合，其他文明行动中，轮到你再读")
            return False
        if t.turn == self._last_turn and not self._force:
            return self._follow(t, now)
        if not self._force:
            if self._pending_turn == t.turn and self._fails >= MAX_FAILS:
                self.status.emit("这回合读取出错，下回合再试。也可以点「刷新」")
                return False
            if not self._settled(t, now):
                return True
        self._read_all(t.turn)
        return False

    def _settled(self, t, now: float) -> bool:
        """刚轮到玩家时游戏可能还在自动存档、弹窗口：等它停下来再读。"""
        if self._pending_turn != t.turn:
            self._pending_turn, self._fails = t.turn, 0
            self._pending_since = self._pending_first = now
            self.status.emit(f"第 {t.turn} 回合，马上开始读取…")
            return False
        flags = self._game.conn.flags
        if t.busy(flags) and now - self._pending_first < SETTLE_MAX:
            self._pending_since = now
            return False
        return now - self._pending_since >= (IDLE_SETTLE if flags else NEW_TURN_SETTLE)

    def _fingerprint(self) -> dict | None:
        """玩家现在的操作指纹。读不到就算了，只是建议不会自动消失。"""
        if self.lite or READ_ONLY_METHODS["get_sync"] in self._game.skips:
            return None
        try:
            return self._run(self._game.get_sync())
        except LuaError as e:
            steplog.note(f"读不到操作指纹：{str(e)[:120]}")
            return None

    def _read_all(self, turn: int) -> None:
        self.status.emit(f"第 {turn} 回合，读取中…")
        t0 = time.time()
        self._sync, self._sync_seen = self._fingerprint(), None  # 先记下来：读取途中玩家动了手，下次能发现
        sit = self._run(collect_situation(self._game, lite=self.lite, fresh=self._force))
        self._fails = 0
        self._last_read = time.time()
        self._emit(sit)
        steplog.note(f"第 {turn} 回合读完，用了 {self._last_read - t0:.1f} 秒")
        self._ensure_names()
        if self.record is not None:
            self.record.saw(self._last_sit, self._findings)
            self.save_record(now=False)
        if self.want_kb:
            self._ensure_kb(sit)
        self.status.emit(f"已连接 · {time.strftime('%H:%M:%S')}")

    def _ensure_names(self):
        """第一次读完以后核对一次名字；换了就用新名字重新出一遍建议。"""
        if self._names_checked:
            return
        self._names_checked = True
        try:
            if self._run(self._game.get_names()) and self._last_sit is not None:
                self._emit(self._last_sit)
        except (TurnBusy, GameSlow):
            self._names_checked = False  # 没读完就结束回合了：下次再来
        except LuaError as e:
            steplog.note(f"读不到游戏里的名字：{str(e)[:120]}")

    def _follow(self, t, now: float) -> bool:
        """这回合已经读过：看看玩家动了什么，只重读变了的那几项，处理掉的建议就自己消失。"""
        self.status.emit(f"已连接 · {time.strftime('%H:%M:%S')}")
        if self._sync is None or self._last_sit is None or self.lite:
            return False
        if t.busy(self._game.conn.flags):  # 单位正在走、战斗正在结算
            return True
        fp = self._fingerprint()
        changed = {k for k, v in (fp or {}).items() if v != self._sync.get(k)}
        if not changed:
            self._sync_seen = None
            return False
        if fp != self._sync_seen or now - self._last_read < SYNC_GAP:  # 玩家还在操作，等他停手
            self._sync_seen = fp
            return True
        sit = self._run(refresh_parts(self._game, self._last_sit, changed, lite=self.lite))
        self._sync, self._sync_seen, self._last_read = fp, None, time.time()
        self._emit(sit)
        return False

    def _emit(self, sit: Situation):
        sit.playstyle = self.playstyle
        self._last_sit = sit
        self._last_turn = sit.overview.turn
        extra = self.tracker.observe(sit)  # 先跑：会标记"本回合免费换卡"，规则要用
        findings = analyze(sit) + extra
        findings.sort(key=order)
        for f in findings:
            f.title, f.detail, f.action = localize(f.title), localize(f.detail), localize(f.action)
        self._findings = findings
        self.updated.emit(sit, findings)
        if self.auto_mark:
            plots = [p for f in findings[:AUTO_MARK_TOP] if f.category != "文明" for p in f.plots]
            self._mark(plots, look=False, labels=False)


# ------------------------------------------------------------------ 后台：问大模型


class LLMWorker(QThread):
    chunk = Signal(str)
    status = Signal(str)
    failed = Signal(str)

    def __init__(self, brief: str, question: str, context: str):
        super().__init__()
        self.brief, self.question, self.context = brief, question, context

    def run(self):
        try:
            for piece in llm.stream_advice(self.brief, self.question, kb=get_kb(), context=self.context):
                if isinstance(piece, llm.Status):
                    self.status.emit(str(piece))
                else:
                    self.chunk.emit(piece)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


# ------------------------------------------------------------------ Windows 全局热键 / 鼠标穿透

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_NOACTIVATE = 0x08000000
    WM_HOTKEY = 0x0312
    MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x2, 0x4, 0x4000
    VK_F1, VK_F2, VK_F3 = 0x70, 0x71, 0x72
    _get_ex = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    _set_ex = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    _get_ex.restype = ctypes.c_ssize_t
    _get_ex.argtypes = [wintypes.HWND, ctypes.c_int]
    _set_ex.restype = ctypes.c_ssize_t
    _set_ex.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]

HOTKEY_CLICK_THROUGH, HOTKEY_TOGGLE, HOTKEY_ASK = 1, 2, 3


# ------------------------------------------------------------------ 悬浮窗

TURN, ROAD, CITY, GUIDE, SET = range(5)  # 第几个标签页
FIRST_READ = ("这个游戏在玩什么", "第一局这样开", "前 50 回合照着做")

CONNECT_STEPS = (
    "用启动器打开文明6（会自动设好显示模式和 Tuner）",
    "开始或读取一局单人游戏",
    "进入地图后等十秒左右，建议会自动出现",
)


class Overlay(QWidget, DragMixin):
    request_refresh = Signal()
    request_focus = Signal(object)
    request_auto_mark = Signal(bool)
    request_clear_marks = Signal()
    request_rebuild_kb = Signal()
    request_playstyle = Signal(object)  # 流派 id 或 None
    request_route = Signal(object)  # 胜利路线；None = 让军师挑
    request_want_kb = Signal(bool)
    request_lite = Signal(bool)
    request_restore_skips = Signal()
    request_save_record = Signal()
    closed = Signal()

    TABS = ("本回合", "路线", "城市", "百科", "设置")

    def __init__(self, quit_on_close: bool = True):
        super().__init__()
        self.quit_on_close = quit_on_close
        self.settings = QSettings("civ6-advisor", "overlay")
        self.click_through = False
        self.bg_alpha = max(120, int(self.settings.value("alpha2", 236)))
        self.scale_name = self.settings.value("font", "标准")
        if self.scale_name not in theme.SCALES:
            self.scale_name = "标准"
        self.sit: Situation | None = None
        self.findings: list[Finding] = []
        self.mutes = Mutes()
        self._prev_keys: set[str] | None = None  # 上回合有哪些建议，用来标「新」
        self._new_keys: set[str] = set()
        self.open_key: str | None = None  # 展开的是哪一条
        self.show_rest = False  # 「有空再看」是否展开
        self.show_all_first = False
        self.mini = False
        self._style_restore = True  # 第一次读到文明时恢复上次的流派开关
        self.ai_on = self.settings.value("ai_on", False, type=bool)  # AI 军师开关
        self.teach_on = self.settings.value("teach_on", True, type=bool)  # 新手小课堂
        self.classroom = teach.Classroom() if MOCK else teach.Classroom.default()
        self.lesson: teach.Lesson | None = None
        self._auto = autoask.AutoState()
        self._ai_auto_reason = ""
        self._ai_q = self._ai_text = self._ai_status = ""
        self.llm_worker: LLMWorker | None = None
        self._hotkeys_ok = False
        self._press_global = None
        self._dragging = False
        self._quitting = False
        self._tray_hint_shown = False
        self._conn = "启动中…"
        self._notice_until = 0.0

        self.setWindowTitle("文明6军师")
        self.setWindowIcon(make_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(theme.set_scale(self.scale_name))
        self._build_tray()
        self._build_ui()
        self._restore_geometry()
        self.setFocusPolicy(Qt.ClickFocus)
        self.setFocus()  # 别让第一个按钮带着焦点框

        self.thread = QThread(self)
        self.worker = GameWorker()
        self.worker.auto_mark = self.settings.value("map_pins", False, type=bool)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start)
        self.worker.updated.connect(self.on_update)
        self.worker.status.connect(self.on_conn)
        self.worker.notice.connect(self.notify)
        self.request_refresh.connect(self.worker.refresh)
        self.request_focus.connect(self.worker.focus)
        self.request_auto_mark.connect(self.worker.set_auto_mark)
        self.request_clear_marks.connect(self.worker.clear_marks)
        self.request_rebuild_kb.connect(self.worker.rebuild_kb)
        self.request_playstyle.connect(self.worker.set_playstyle)
        self.request_route.connect(self.worker.set_route)
        self.request_want_kb.connect(self.worker.set_want_kb)
        self.request_lite.connect(self.worker.set_lite)
        self.request_restore_skips.connect(self.worker.restore_skips)
        self.request_save_record.connect(self.worker.save_record)
        self.worker.skips_changed.connect(self.on_skips)
        self.worker.kb_ready.connect(self.guide.home)
        QApplication.instance().aboutToQuit.connect(self.shutdown)  # 注销、关机时也要好好断开
        if self.ai_on:
            self.set_ai_on(True)  # 恢复上次的 AI 军师开关
        if self.settings.value("mini", False, type=bool):
            self.set_mini(True)
        prev = steplog.last_unfinished()
        if not MOCK:
            self._begin_record()
        if prev and not MOCK:
            # 上次读到一半连军师自己也没了（死机、断电、被强制关闭）：先不读那一项
            item = steplog.group(prev)
            if item in ESSENTIAL:
                self.act_lite.setChecked(True)
                how = "已自动开启省心模式（设置页可关）"
            else:
                Skips.default().add(item)
                how = "这次先不读它（设置页可恢复）"
            self.notify(f"上次读到「{item}」时中断，{how}。如果是游戏崩溃，请在设置页导出诊断报告发给开发者", 40)
        self.worker.lite = self.act_lite.isChecked()  # 线程还没启动，直接设
        self.thread.start()

    def _begin_record(self):
        """这次运行从头到尾留一份记录；在启动器里设置过，就自动存到玩家自己的 GitHub。"""
        saved = QSettings("civ6-advisor", "launcher")
        token = saved.value("logs_token", "")
        rec = self.worker.record = runlog.RunLog()
        rec.secrets = tuple(s for s in (token, saved.value("llm_key", "")) if s)
        rec.begin()
        if token and logsync.current is None:
            logsync.start(token)
        self._show_log_state()

    # ---------------- 界面骨架

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.full = QWidget()
        root.addWidget(self.full)
        self.mini_bar = self._build_mini()
        self.mini_bar.hide()
        root.addWidget(self.mini_bar)

        body = QVBoxLayout(self.full)
        body.setContentsMargins(14, 10, 10, 6)
        body.setSpacing(7)

        # 标题：第几回合最大，其他都是次要的
        bar = QHBoxLayout()
        bar.setSpacing(4)
        who = QVBoxLayout()
        who.setSpacing(0)
        self.title = label("文明6军师", "turn", wrap=False)
        self.subtitle = ElideLabel("", "dim")
        who.addWidget(self.title)
        who.addWidget(self.subtitle)
        bar.addLayout(who, 1)
        self.btn_ask = button("AI", tip="开启：AI 在关键回合自动给攻略，也能在下方提问；关闭：只用本地分析（Ctrl+Shift+F3）",
                              on=lambda: self.set_ai_on(not self.ai_on))
        self.btn_ask.setCheckable(True)
        bar.addWidget(self.btn_ask, 0, Qt.AlignTop)
        bar.addWidget(button("精简", "plain", "收成一条，只显示最要紧的一件事", lambda: self.set_mini(True)), 0, Qt.AlignTop)
        bar.addWidget(button("隐藏", "plain", "隐藏到右下角托盘（Ctrl+Shift+F2 再显示）", self.hide_to_tray), 0, Qt.AlignTop)
        body.addLayout(bar)

        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.tab_btns = []
        for i, name in enumerate(self.TABS):
            b = button(name, "tab", on=lambda i=i: self.set_tab(i))
            b.setCheckable(True)
            self.tab_btns.append(b)
            tabs.addWidget(b)
        tabs.addStretch()
        body.addLayout(tabs)

        self.pages = QStackedWidget()
        body.addWidget(self.pages, 3)

        # 本回合
        turn_page = QWidget()
        tl = QVBoxLayout(turn_page)
        tl.setContentsMargins(0, 2, 0, 0)
        tl.setSpacing(8)
        self.strip = QWidget()
        sl = QHBoxLayout(self.strip)
        sl.setContentsMargins(0, 0, 4, 0)
        sl.setSpacing(18)
        self.tech_card, self.civic_card = TrackStrip("科技"), TrackStrip("市政")
        sl.addWidget(self.tech_card, 1)
        sl.addWidget(self.civic_card, 1)
        self.strip.hide()
        tl.addWidget(self.strip)
        self.goal = ClickFrame("goal")  # 这局的路线走到哪了，现在差什么
        self.goal.setToolTip("点开看整条路线")
        self.goal.clicked.connect(lambda: self.set_tab(ROAD))
        gl = QHBoxLayout(self.goal)
        gl.setContentsMargins(9, 5, 8, 5)
        gl.setSpacing(8)
        self.goal_step = label("", "dim", wrap=False)
        self.goal_text = ElideLabel("", "")
        gl.addWidget(self.goal_step)
        gl.addWidget(self.goal_text, 1)
        gl.addWidget(label("›", "dim", wrap=False))
        self.goal.hide()
        tl.addWidget(self.goal)
        self.scroll, self.list_layout = scroll_page()
        tl.addWidget(self.scroll, 1)
        self.pages.addWidget(turn_page)
        # 路线 / 城市 / 百科 / 设置
        self.road = RoadPage()
        self.road.pick.connect(self._pick_route)
        self.road.style.connect(self._toggle_playstyle)
        self.road.read.connect(self.read)
        self.pages.addWidget(self.road)
        area, self.city_layout = scroll_page()
        self.pages.addWidget(area)
        self.guide = GuidePage(self.classroom)
        self.guide.want_data.connect(self._read_game_data)
        self.guide.left.connect(self._left_article)
        self.guide.query.installEventFilter(self)
        self.pages.addWidget(self.guide)
        area, self.set_layout = scroll_page()
        self.pages.addWidget(area)
        self._build_settings()

        self.ai = QTextBrowser()
        self.ai.setOpenLinks(False)
        self.ai.hide()
        body.addWidget(self.ai, 2)
        self.ask_box = QLineEdit()
        self.ask_box.setPlaceholderText("问军师，比如「下一座城放哪」，回车发送")
        self.ask_box.returnPressed.connect(self._submit_question)
        self.ask_box.installEventFilter(self)
        self.ask_box.hide()
        body.addWidget(self.ask_box)

        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.status = ElideLabel("启动中…", "faint")
        self.status.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        foot.addWidget(self.status, 1)
        foot.addWidget(button("刷新", "link", "马上重新读一次", self.request_refresh.emit))
        foot.addWidget(QSizeGrip(self), 0, Qt.AlignBottom | Qt.AlignRight)
        body.addLayout(foot)

        self.set_tab(0)
        self._render_list()
        self._render_cities()
        self.road.show_sit(None)

    def _build_mini(self) -> ClickFrame:
        bar = ClickFrame("mini")
        bar.setToolTip("点一下展开")
        bar.clicked.connect(lambda: self.set_mini(False))
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 7, 8, 7)
        lay.setSpacing(9)
        self.mini_badge_box = QHBoxLayout()
        lay.addLayout(self.mini_badge_box)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.mini_title = ElideLabel("文明6军师", "strong")
        self.mini_text = ElideLabel("", "dim")
        col.addWidget(self.mini_title)
        col.addWidget(self.mini_text)
        lay.addLayout(col, 1)
        self.mini_more = label("", "faint", wrap=False)
        lay.addWidget(self.mini_more)
        lay.addWidget(button("展开", "plain", on=lambda: self.set_mini(False)))
        return bar

    def _build_settings(self):
        lay = self.set_layout
        lay.setSpacing(8)

        def section(text):
            if lay.count():
                lay.addSpacing(6)
            lay.addWidget(label(text, "section"))

        def check(act: QAction, title: str, note: str):
            c = Check(title)
            c.setChecked(act.isChecked())
            c.toggled.connect(act.setChecked)
            act.toggled.connect(c.setChecked)
            box, row = QVBoxLayout(), QHBoxLayout()
            box.setSpacing(0)
            row.setContentsMargins(25, 0, 0, 2)
            row.addWidget(label(note, "faint"))
            box.addWidget(c)
            box.addLayout(row)
            lay.addLayout(box)

        section("显示")
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(label("字号", wrap=False))
        self.font_btns = {}
        for name in theme.SCALES:
            b = button(name, on=lambda n=name: self.set_font(n))
            b.setCheckable(True)
            b.setChecked(name == self.scale_name)
            self.font_btns[name] = b
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(label("背景深浅", wrap=False))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(120, 255)
        self.slider.setValue(self.bg_alpha)
        self.slider.valueChanged.connect(self._set_alpha)
        row.addWidget(self.slider, 1)
        lay.addLayout(row)
        check(self.act_through, "鼠标穿透", "点击直接落到游戏上。解除：Ctrl+Shift+F1，或托盘菜单。")

        section("建议")
        check(self.act_teach, "新手小课堂", "第一次遇到某个概念时，用两三句话讲清楚。每课只讲一次。")
        check(self.act_lite, "省心模式", "少读一些数据，游戏更稳；选址、商路、伟人、对手相关的建议会少。")
        check(self.act_mark, "在地图上插旗（实验）", "点「看位置」时插上标记。可能让游戏不稳定，遇到闪退请关掉。")

        self.skip_box = QFrame()
        self.skip_box.setObjectName("panel")
        sb = QHBoxLayout(self.skip_box)
        sb.setContentsMargins(10, 8, 8, 8)
        self.skip_text = label("", "dim")
        sb.addWidget(self.skip_text, 1)
        sb.addWidget(button("恢复", tip="重新读这几项", on=self.request_restore_skips.emit), 0, Qt.AlignTop)
        self.skip_box.hide()
        lay.addWidget(self.skip_box)

        section("工具")
        for pair in ((("本局复盘", self.show_review, "这局到目前为止最常见的失误和改进方法"),
                      ("复制局势简报", self.copy_brief, "粘贴给任何聊天 AI，让它帮你分析")),
                     (("导出诊断报告", self.export_report, "游戏崩溃或建议不对时，把它发给开发者"),
                      ("重建资料库", self.request_rebuild_kb.emit, "换了模组或 DLC 以后用")),
                     (("小课堂重讲一遍", self._reset_lessons, "清空讲过的记录"),
                      ("恢复隐藏的建议", self._unmute, "把点过「先别提」的都放出来"))):
            row = QHBoxLayout()
            row.setSpacing(6)
            for text, fn, tip in pair:
                row.addWidget(button(text, tip=tip, on=fn), 1)
            lay.addLayout(row)

        section("运行日志")
        self.log_text = label("", "dim")
        lay.addWidget(self.log_text)
        self.log_btns = QWidget()
        row = QHBoxLayout(self.log_btns)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(button("现在存一次", tip="觉得哪里不对时点一下，把这一刻的情况存下来", on=self._save_log_now), 1)
        row.addWidget(button("打开仓库", tip="在浏览器里看存过的记录", on=self._open_logs), 1)
        lay.addWidget(self.log_btns)
        self._show_log_state()

        section("快捷键（游戏里也能按）")
        lay.addWidget(label("Ctrl+Shift+F1　鼠标穿透\nCtrl+Shift+F2　显示或隐藏\nCtrl+Shift+F3　开关 AI 军师", "dim"))
        lay.addSpacing(4)
        lay.addWidget(button("退出军师", on=self.quit_app), 0, Qt.AlignLeft)
        lay.addStretch()

    def _build_tray(self):
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip("文明6军师")
        menu = QMenu()

        def act(text, fn=None, checked=None):
            a = QAction(text, menu)
            if checked is not None:
                a.setCheckable(True)
                a.setChecked(checked)
                a.toggled.connect(fn)
            elif fn:
                a.triggered.connect(lambda *_: fn())
            return a

        self.act_show = act("隐藏悬浮窗", self.toggle_visible)
        self.act_through = act("鼠标穿透", self.set_click_through, False)
        self.act_ai = QAction("AI 军师", menu, checkable=True)
        self.act_ai.triggered.connect(lambda on: self.set_ai_on(on))
        self.act_teach = act("新手小课堂", self.set_teach_on, self.teach_on)
        self.act_lite = act("省心模式（少读数据，游戏更稳）", self._set_lite, self.settings.value("lite", False, type=bool))
        self.act_mark = act("在地图上插旗（实验，可能不稳定）", self._set_auto_mark,
                            self.settings.value("map_pins", False, type=bool))
        for group in ((self.act_show, act("窗口位置复位", self._reset_position), self.act_through),
                      (self.act_ai, self.act_teach, self.act_lite, self.act_mark),
                      (act("本局复盘", self.show_review), act("立即刷新", self.request_refresh.emit),
                       act("清除地图标记", self.request_clear_marks.emit), act("导出诊断报告", self.export_report)),
                      (act("退出", self.quit_app),)):
            for a in group:
                menu.addAction(a)
            menu.addSeparator()
        menu.setStyleSheet(theme.qss())
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = rounded(self.rect())
        bg = QColor(theme.GROUND)
        bg.setAlpha(self.bg_alpha // 2 if self.click_through else self.bg_alpha)
        p.fillPath(path, bg)
        edge = QColor(theme.LINE)
        edge.setAlpha(110 if self.click_through else 255)
        p.setPen(edge)
        p.drawPath(path)

    # ---------------- 标签页 / 字号 / 精简

    def set_tab(self, i: int):
        self._came_from: int | None = None
        self.pages.setCurrentIndex(i)
        for k, b in enumerate(self.tab_btns):
            b.setChecked(k == i)
        page = self.pages.widget(i)
        for area in [page] if isinstance(page, QScrollArea) else page.findChildren(QScrollArea):
            QTimer.singleShot(0, lambda lay=area.widget().layout(): (lay.invalidate(), lay.activate()))  # 第一次显示时滚动条刚占了宽度，行高要重算

    def set_font(self, name: str):
        self.scale_name = name
        self.settings.setValue("font", name)
        for n, b in self.font_btns.items():
            b.setChecked(n == name)
        self.setStyleSheet(theme.set_scale(name))
        self._render_all()
        if self.mini:
            self._fit_mini()
        else:
            self._fit_min()

    def _set_alpha(self, v: int):
        self.bg_alpha = v
        self.settings.setValue("alpha2", v)
        self.update()

    def set_mini(self, on: bool):
        if on == self.mini:
            return
        if on:
            self._full_size = self.size()
        self.mini = on
        self.settings.setValue("mini", on)
        self.full.setVisible(not on)
        self.mini_bar.setVisible(on)
        if on:
            self._fit_mini()
        else:
            self.setMaximumHeight(16777215)
            self._fit_min()
            self.resize(getattr(self, "_full_size", QSize(420, 760)))
            self._keep_on_screen()

    def _fit_mini(self):
        self.mini_bar.ensurePolished()
        h = self.mini_bar.sizeHint().height()
        self.setMinimumSize(260, h)
        self.setMaximumHeight(h)
        self.resize(self.width(), h)

    # ---------------- 状态栏

    def on_conn(self, text: str):
        """连接状态：每几秒刷新一次。刚做完的操作反馈优先显示，不会被它冲掉。"""
        changed = text != self._conn
        self._conn = text
        self._show_log_state()
        if self.sit is None and changed:
            self._render_list()
        if time.time() >= self._notice_until:
            self._show_conn()

    def _conn_ok(self) -> bool:
        return not any(k in self._conn for k in ("未连接", "出错"))

    def _show_conn(self):
        if time.time() < self._notice_until - 0.05:
            return
        text, tip = self._conn, ""
        if self.sit is not None and not self._conn_ok():
            text = f"和游戏断开了，下面是第 {self.sit.overview.turn} 回合的内容"
        elif self.sit is not None and self.sit.errors:
            text += f"（{len(self.sit.errors)} 项没读到）"
            tip = "这些数据没读到，相关建议会缺：\n" + "\n".join(e[:90] for e in self.sit.errors[:8])
        self._status_style("faint" if self._conn_ok() else "warn", text, tip)

    def _status_style(self, name: str, text: str, tip: str = ""):
        self.status.setText(text)
        self.status.setToolTip(tip or text)
        if self.status.objectName() != name:
            self.status.setObjectName(name)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)

    @Slot(object)
    def on_skips(self, labels):
        """有几项因为「读它时游戏断开过」不再读了：在设置页说明，可以恢复。"""
        self.skip_box.setVisible(bool(labels))
        self.skip_text.setText(f"读「{'、'.join(labels)}」时和游戏断开过，现在不读它，相关建议会少。" if labels else "")

    @Slot(str)
    def notify(self, text: str, seconds: float = NOTICE_SECONDS):
        self._notice_until = time.time() + seconds
        self._status_style("dim", text)
        QTimer.singleShot(int(seconds * 1000), self._show_conn)

    # ---------------- 数据

    @Slot(object, object)
    def on_update(self, sit: Situation, findings: list[Finding]):
        old = self.sit
        new_turn = old is None or sit.overview.turn != old.overview.turn
        if old is not None and sit.overview.turn < old.overview.turn:
            self.mutes.clear()  # 读档或开了新的一局
            self._prev_keys = None
        self.sit, self.findings = sit, findings
        if new_turn:
            keys = {key(f) for f in findings}
            self._new_keys = keys - self._prev_keys if self._prev_keys is not None else set()
            self._prev_keys = keys
            self.show_all_first = False
            self.open_key = None
            top = next((f for f in self._items() if f.priority <= Priority.HIGH), None)
            if top:
                self.open_key = key(top)
            self._pick_lesson()
        self.guide.connected = not MOCK
        self._render_all()
        self._restore_playstyle()
        if new_turn:
            self.scroll.verticalScrollBar().setValue(0)
            self._maybe_auto_ask(sit, findings)
        self._show_conn()

    def _items(self) -> list[Finding]:
        """建议列表：文明的阶段重点在「文明」页，点过「处理好了」的不显示。"""
        if not self.sit:
            return []
        return self.mutes.visible([f for f in self.findings if f.category != "文明"], self.sit.overview.turn)

    def _render_all(self):
        sit = self.sit
        if sit:
            o = sit.overview
            who = (sit.civ.civ_name, sit.civ.leader_name) if sit.civ else (o.civ_name, o.leader_name)
            self.title.setText(f"第 {o.turn} 回合")
            self.subtitle.setText(f"{who[0]}，{who[1]}　{game_phase(sit)}")
            self.tray.setToolTip(f"文明6军师，第 {o.turn} 回合")
            tech, civic = tracks(sit)
            self.tech_card.show_track(tech)
            self.civic_card.show_track(civic)
            self.strip.setVisible(tech is not None or civic is not None)
            self._safely(self._render_goal)
        self._render_list()
        self._render_cities()
        self._safely(lambda: self.road.show_sit(sit))
        self._safely(lambda: self.guide.show_sit(sit))

    def _safely(self, draw):
        """这几块画不出来，不能连累「本回合」的建议。"""
        try:
            draw()
        except Exception as e:  # noqa: BLE001
            steplog.note(f"界面没画出来 {type(e).__name__}: {str(e)[:160]}｜{steplog.where(e.__traceback__)}")

    def _render_goal(self):
        """「本回合」顶上一行：路线走到第几步，现在最该做什么。"""
        v = route.view(self.sit) if self.sit.route else None
        self.goal.setVisible(v is not None)
        self._goal_now = ""
        if v is None:
            return
        self._goal_now = localize(v.next.line if v.next else "这一步都做到了，照这样继续")
        self.goal_step.setText(f"{v.route.kind}路线，第 {v.index + 1} 步")
        self.goal_text.setText(self._goal_now)

    # ---------------- 本回合

    def _render_empty(self):
        lay = self.list_layout
        head = {"等待": "正在等你进入对局", "已进入": "已经进入对局，马上开始读", "读取中": "正在读这一回合",
                "马上开始": "正在读这一回合", "其他文明": "等轮到你的回合", "启动中": "正在连接游戏", "出错": "读取出错了"}
        title = next((v for k, v in head.items() if k in self._conn), "还没连上文明6")
        lay.addSpacing(18)
        lay.addWidget(label(title, "h2"))
        lay.addSpacing(6)
        if self._conn.startswith("未连接："):  # 知道具体原因：直接说，别让玩家照着步骤白忙
            lay.addWidget(label(self._conn.removeprefix("未连接：") + "。"))
            lay.addStretch()
            return
        for i, t in enumerate(CONNECT_STEPS, 1):
            row = QHBoxLayout()
            row.setSpacing(9)
            row.addWidget(HexBadge(str(i), 3), 0, Qt.AlignTop)
            row.addWidget(label(t), 1)
            lay.addLayout(row)
            lay.addSpacing(4)
        lay.addSpacing(8)
        lay.addWidget(label("已经在对局里却一直没反应？多半是 Tuner 没开：退出游戏，用启动器重新打开。还不行就导出诊断报告发给开发者。", "dim"))
        lay.addWidget(button("导出诊断报告", on=self.export_report), 0, Qt.AlignLeft)
        lay.addSpacing(10)
        lay.addWidget(label("第一次玩？等的时候可以先看", "section"))
        for title in FIRST_READ:
            row = LinkRow(title)
            row.clicked.connect(lambda t=title: self.read(guide.find(t)))
            lay.addWidget(row)
        lay.addStretch()

    def _render_list(self):
        lay = self.list_layout
        bar = self.scroll.verticalScrollBar()
        pos = bar.value()
        clear_layout(lay)
        if self.sit is None:
            self._render_empty()
            self._render_mini([])
            return
        items = self._items()
        first = [f for f in items if f.priority <= Priority.HIGH]
        rest = [f for f in items if f.priority > Priority.HIGH]
        self.tab_btns[0].setText(f"本回合 {len(first)}" if first else "本回合")
        if first:
            lay.addWidget(label("先做这些", "section"))
            shown = first if self.show_all_first else first[:MAX_FIRST]
            for f in shown:
                lay.addWidget(self._make_row(f))
            if len(first) > len(shown):
                lay.addWidget(button(f"还有 {len(first) - len(shown)} 条也要处理", "link", on=self._show_first), 0, Qt.AlignLeft)
        else:
            lay.addWidget(label("没有非做不可的事，可以放心点下一回合。", "good"))
        if self.lesson:
            lay.addSpacing(6)
            lay.addWidget(self._lesson_note())
        if rest:
            lay.addSpacing(8)
            open_rest = self.show_rest or not first
            head = QHBoxLayout()
            head.addWidget(label(f"有空再看，{len(rest)} 条", "section", wrap=False))
            head.addStretch()
            if first:
                head.addWidget(button("收起" if open_rest else "展开", "link", on=self._toggle_rest))
            lay.addLayout(head)
            if open_rest:
                for f in rest:
                    lay.addWidget(self._make_row(f))
        lay.addStretch()
        self._render_mini(items)
        QTimer.singleShot(0, lambda: bar.setValue(min(pos, bar.maximum())))

    def _make_row(self, f: Finding) -> AdviceRow:
        k = key(f)
        row = AdviceRow(f, self.sit, is_open=k == self.open_key, is_new=k in self._new_keys, article=guide.about(f))
        row.clicked.connect(lambda k=k: self._toggle_row(k))
        row.locate.connect(self.request_focus.emit)
        row.done.connect(self._done)
        row.snooze.connect(self._snooze)
        row.explain.connect(self.read)
        return row

    def _toggle_row(self, k: str):
        self.open_key = None if self.open_key == k else k
        self._render_list()

    def _after_mute(self):
        nxt = next((f for f in self._items() if f.priority <= Priority.HIGH), None)
        self.open_key = key(nxt) if nxt else None  # 处理完一条，自动展开下一条
        self._render_list()

    def _done(self, f: Finding):
        self.mutes.done(f, self.sit.overview.turn)
        self._after_mute()

    def _snooze(self, f: Finding):
        self.mutes.snooze(f, self.sit.overview.turn)
        self.notify(f"10 回合内不再提「{f.title}」，设置页可以恢复")
        self._after_mute()

    def _unmute(self):
        self.mutes.clear()
        self._render_list()
        self.notify("隐藏的建议都放出来了")

    def _show_first(self):
        self.show_all_first = True
        self._render_list()

    def _toggle_rest(self):
        self.show_rest = not self.show_rest
        self._render_list()

    def _render_mini(self, items: list[Finding]):
        clear_layout(self.mini_badge_box)
        top = items[0] if items and items[0].priority <= Priority.HIGH else None
        if top:
            self.mini_badge_box.addWidget(HexBadge(CATEGORY_CHAR.get(top.category, top.category[:1]), int(top.priority)))
            self.mini_title.setText(top.title)
            self.mini_text.setText((top.action or top.detail).replace("\n", " "))
            n = sum(1 for f in items if f.priority <= Priority.HIGH) - 1
            self.mini_more.setText(f"还有 {n} 件" if n else "")
        else:
            self.mini_title.setText(f"第 {self.sit.overview.turn} 回合" if self.sit else "文明6军师")
            goal = getattr(self, "_goal_now", "")
            self.mini_text.setText(("没有非做不可的事" + (f"。路线：{goal}" if goal else "")) if self.sit else "还没连上游戏，点开看怎么连")
            self.mini_more.setText("")

    # ---------------- 城市

    def _render_cities(self):
        lay = self.city_layout
        clear_layout(lay)
        sit = self.sit
        if sit is None or not sit.cities:
            self.tab_btns[CITY].setText("城市")
            lay.addWidget(label("建好第一座城后，这里会列出每座城在造什么。" if sit else "连上游戏后显示。", "dim"))
            lay.addStretch()
            return
        rows = city_overview(sit)
        idle = sum(1 for r in rows if r.idle)
        self.tab_btns[CITY].setText(f"城市 {idle}" if idle else "城市")
        self.tab_btns[CITY].setToolTip(f"{idle} 座城没在造东西" if idle else "")
        st = empire_status(sit)

        def cnt(have, queued, name):
            if have + queued == 0:
                return f"<span style='color:{theme.WARN}'>没有{name}</span>"
            return f"{name} {have} 个" + (f"，{queued} 个在造" if queued else "")

        lay.addWidget(label("&nbsp;&nbsp;&nbsp; ".join((f"{len(rows)} 座城（前期目标约 {st['target']} 座）",
                                         cnt(st["settlers"], st["settlers_queued"], "开拓者"),
                                         cnt(st["builders"], st["builders_queued"], "建造者"))), "dim", rich=True))
        for r in sorted(rows, key=lambda r: (not r.idle, not r.is_capital)):
            row = CityRow(r)
            c = r.city
            row.clicked.connect(lambda c=c: self.request_focus.emit([Plot(c.x, c.y, "city", c.name)]))
            lay.addWidget(hrule())
            lay.addWidget(row)
        lay.addStretch()

    # ---------------- 路线 / 流派 / 百科

    def read(self, article):
        """从别的页面跳到百科里的一篇，看完点返回还回到原来那一页。"""
        if article is not None:
            back = self.pages.currentIndex()
            self.guide.trail.clear()
            self.guide.open(article)
            self.set_tab(GUIDE)
            self._came_from = back

    def _left_article(self):
        if self._came_from is not None:
            self.set_tab(self._came_from)

    def _pick_route(self, kind):
        self.notify(f"之后按{kind}胜利给建议" if kind else "路线交给军师挑")
        self.request_route.emit(kind)

    def _read_game_data(self):
        self.notify("正在从游戏里读，第一次要十几到三十秒", 30)
        self.request_want_kb.emit(True)

    def _restore_playstyle(self):
        """这个文明上次开过流派：新连上时自动打开。"""
        ps = playstyle_for(self.sit.civ.civ_type) if self.sit.civ else None
        if self._style_restore and ps:
            self._style_restore = False
            if self.sit.playstyle != ps.id and self.settings.value(f"playstyle/{ps.civ}", False, type=bool):
                self.request_playstyle.emit(ps.id)

    def _toggle_playstyle(self):
        sit = self.sit
        ps = playstyle_for(sit.civ.civ_type) if sit and sit.civ else None
        if not ps:
            return
        turn_on = sit.playstyle != ps.id
        self.settings.setValue(f"playstyle/{ps.civ}", turn_on)
        self.notify(f"之后按「{ps.name}」给建议" if turn_on else "已恢复常规建议")
        self.request_playstyle.emit(ps.id if turn_on else None)

    # ---------------- 新手小课堂 / 复盘

    def _pick_lesson(self):
        lesson = self.classroom.next(self.sit, self.findings) if self.teach_on and self.sit else None
        if lesson is not None:
            self.lesson = lesson
            self.classroom.mark(lesson.id)  # 讲过就算，避免没点「知道了」时反复出现

    def _lesson_note(self) -> QFrame:
        box = QFrame()
        box.setObjectName("note")
        ll = QVBoxLayout(box)
        ll.setContentsMargins(11, 2, 6, 3)
        ll.setSpacing(2)
        done, total = self.classroom.progress
        head = QHBoxLayout()
        head.addWidget(label(self.lesson.title, "strong"), 1)
        head.addWidget(button("知道了", "link", on=self._dismiss_lesson), 0, Qt.AlignTop)
        ll.addLayout(head)
        ll.addWidget(label(localize(self.lesson.text), "dim"))
        foot = QHBoxLayout()
        foot.addWidget(label(f"新手小课堂，第 {done} 课，共 {total} 课", "faint"), 1)
        full = guide.find(self.lesson.more)
        if full:
            foot.addWidget(button("详细看", "link", f"百科：{full.title}", lambda: self.read(full)), 0, Qt.AlignTop)
        ll.addLayout(foot)
        return box

    def _dismiss_lesson(self):
        self.lesson = None
        self._render_list()

    def set_teach_on(self, on: bool):
        self.teach_on = on
        self.settings.setValue("teach_on", on)
        if not on:
            self.lesson = None
        else:
            self._pick_lesson()
        self._render_list()

    def _reset_lessons(self):
        self.classroom.reset()
        self.notify("小课堂已重置：之后遇到的概念会重新讲一遍")
        if self.teach_on and self.sit:
            self._next_lesson()

    def _maybe_auto_ask(self, sit, findings) -> bool:
        """新回合按自动分析设置决定要不要自动问 AI。返回是否发起了。"""
        reason = autoask.auto_reason("smart" if self.ai_on else "off", sit, findings, self._auto)
        if not reason or not llm.is_configured() or not self.isVisible():
            return False
        if self.llm_worker and self.llm_worker.isRunning():
            return False
        self.ask_ai(autoask.question_for(reason), auto_reason=reason)
        return True

    def show_review(self):
        text = self.worker.tracker.review(self.sit)
        dlg = QDialog(self)
        dlg.setWindowTitle("本局复盘")
        dlg.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)
        dlg.setStyleSheet(f"QDialog {{ background: {theme.GROUND}; }}" + theme.qss(theme.SCALES[self.scale_name]))
        dlg.resize(480, 540)
        lay = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.setPlainText(text)
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch()
        b_copy = button("复制全文")
        b_copy.clicked.connect(lambda: (QApplication.clipboard().setText(text), b_copy.setText("已复制")))
        row.addWidget(b_copy)
        row.addWidget(button("关闭", on=dlg.accept))
        lay.addLayout(row)
        dlg.show()
        self._review_dlg = dlg  # 保持引用

    # ---------------- 问 AI

    def set_ai_on(self, on: bool):
        """AI 军师开关：开启后马上分析一次，之后在关键回合自动给攻略；关闭恢复纯本地分析。"""
        if on and not llm.is_configured():
            on = False
            self.notify("还没填 API Key：在启动器里填好再打开 AI 军师", 12)
        self.ai_on = self.worker.ai_on = on
        self.ai.setVisible(on)
        self.ask_box.setVisible(on)
        self.request_want_kb.emit(on)
        self.settings.setValue("ai_on", on)
        self.btn_ask.setChecked(on)
        self.act_ai.setChecked(on)
        if not on:
            if self.ask_box.hasFocus():
                self._enable_typing(False)
            return
        self._auto = autoask.AutoState()  # 重新开启时当作刚连上，先整体分析一次
        self.ai.setPlainText("读到游戏数据后开始分析。" if not self.sit else "可以直接提问；到关键回合也会自动分析。")
        if self.sit:
            self._maybe_auto_ask(self.sit, self.findings)

    def export_report(self):
        """诊断报告：完整的写成文件，简短的复制到剪贴板。"""
        game, info = self.worker._game, self.worker.info()
        rec = self.worker.record or runlog.RunLog()
        runlog.write(steplog.REPORT_FILE, rec.compose(info, game, self.sit, self.findings))
        if self.sit:
            o = self.sit.overview
            info["对局"] = f"第 {o.turn} 回合 · {self.sit.civ.civ_name if self.sit.civ else o.civ_name}"
            if self.sit.errors:
                info["本回合读取失败"] = "；".join(self.sit.errors)[:500]
        short = steplog.report(info, samples=dict(game.conn.samples) if game is not None else None)
        QApplication.clipboard().setText(runlog.scrub(short, rec.secrets))
        self.notify(f"诊断报告存在 {steplog.REPORT_FILE}，发这个文件最好查。简短版也复制了，可以直接粘贴", 15)

    def _show_log_state(self):
        s = logsync.current
        self.log_btns.setVisible(s is not None and s.ok)
        text = ("每次运行的记录都留在这台电脑上。想自动存到你的 GitHub，在启动器里设置。" if s is None else
                logsync.describe() + ("" if s.ok else "（在启动器的「运行日志」那里处理）") + "。")
        if self.log_text.text() != text:
            self.log_text.setText(text)

    def _save_log_now(self):
        if self.worker.record is not None:
            self.worker.record.wanted = True
        self.request_save_record.emit()
        self.notify("正在把这一刻的情况存到 GitHub")
        QTimer.singleShot(4000, self._show_log_state)

    def _open_logs(self):
        if logsync.current is not None and logsync.current.repo:
            webbrowser.open(f"https://github.com/{logsync.current.repo}")
        else:
            self.notify(logsync.describe())

    def copy_brief(self):
        """把发给 AI 的同一份内容（系统提示 + 局势简报 + 相关资料）复制到剪贴板，方便贴进任何聊天 AI。"""
        if not self.sit:
            self.notify("还没有读到游戏数据")
            return
        text = "\n\n".join([
            "【请按下面的要求当我的文明6军师】\n" + llm.OVERLAY_SYSTEM,
            report.full_brief(self.sit, self.findings),
            get_kb().context_for(self.sit),
            "这回合我该做什么？",
        ])
        QApplication.clipboard().setText(text)
        self.notify(f"已复制第 {self.sit.overview.turn} 回合局势简报（{len(text)} 字），粘贴到聊天里即可")

    def ask_ai(self, question: str = "", auto_reason: str = ""):
        if not self.ai_on:
            return
        if self.llm_worker and self.llm_worker.isRunning():
            return
        if not self.isVisible():
            self.toggle_visible()
        self.ai.show()
        if not self.sit:
            self.ai.setPlainText("还没有读到游戏数据，进入对局后再问。")
            return
        if not llm.is_configured():
            self.ai.setPlainText(
                "还没配置大模型。在启动器里填写 API Key，或设置环境变量后重启：\n"
                "CIV6_LLM_API_KEY=你的key\n"
                "CIV6_LLM_BASE_URL=https://api.deepseek.com/v1（默认）\n"
                "CIV6_LLM_MODEL=deepseek-flash（默认）"
            )
            return
        self._ai_q = "" if auto_reason else question
        self._ai_auto_reason = auto_reason
        self._ai_text = ""
        self._ai_status = "军师思考中…"
        self._show_ai()
        self._render_list()
        context = get_kb().context_for(self.sit)
        self.llm_worker = LLMWorker(report.full_brief(self.sit, self.findings), question, context)
        self.llm_worker.chunk.connect(self._on_chunk)
        self.llm_worker.status.connect(self._on_ai_status)
        self.llm_worker.failed.connect(lambda m: self.ai.setPlainText("❌ " + m))
        self.llm_worker.finished.connect(self._ai_done)
        self.llm_worker.start()

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent

        if obj in (getattr(self, "ask_box", None), self.guide.query):
            if ev.type() == QEvent.MouseButtonPress:
                self._enable_typing(True, box=obj)
            elif ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Escape:
                self._enable_typing(False)
                return True
            elif ev.type() == QEvent.FocusOut:
                self._enable_typing(False, give_back=False)
        return super().eventFilter(obj, ev)

    def _enable_typing(self, on: bool, give_back: bool = True, box: QLineEdit | None = None):
        """悬浮窗平时不抢焦点。点了输入框才把键盘要过来，打完还给游戏。"""
        if on and box is not None:
            self._typing_box = box
        if on == getattr(self, "_typing", False):
            return
        self._typing = on
        if IS_WIN:
            hwnd = int(self.winId())
            ex = _get_ex(hwnd, GWL_EXSTYLE)
            if on:
                self._prev_fg = user32.GetForegroundWindow()
                _set_ex(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
                user32.SetForegroundWindow(hwnd)
            else:
                _set_ex(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
                if give_back and getattr(self, "_prev_fg", None):
                    user32.SetForegroundWindow(self._prev_fg)  # 焦点还给游戏
        target = getattr(self, "_typing_box", self.ask_box)
        if on:
            self.activateWindow()
            target.setFocus()
        else:
            target.clearFocus()

    def _submit_question(self):
        q = self.ask_box.text().strip()
        self._enable_typing(False)
        if q:
            self.ask_ai(q)

    def _on_ai_status(self, text: str):
        self._ai_status = text
        self._show_ai()

    def _on_chunk(self, piece: str):
        self._ai_status = ""
        self._ai_text += piece
        self._show_ai()

    def _ai_done(self):
        self.ask_box.clear()
        self.ask_box.setPlaceholderText("继续问军师…（回车发送）")

    def _show_ai(self):
        """AI 的回答按 Markdown 显示；正在往下写时跟着滚动，玩家往上翻了就不抢。"""
        sb = self.ai.verticalScrollBar()
        follow = sb.value() >= sb.maximum() - 30
        pos = sb.value()
        parts = []
        if self._ai_auto_reason:
            parts.append(f"*自动分析：{self._ai_auto_reason}*")
        if self._ai_q:
            parts.append(f"**{self._ai_q}**")
        if self._ai_status:
            parts.append(f"*{self._ai_status}*")
        if self._ai_text:
            parts.append(re.sub(r"(?<!\n)\n(?!\n)", "  \n", self._ai_text))
        self.ai.setMarkdown("\n\n".join(parts))
        sb.setValue(sb.maximum() if follow else pos)

    # ---------------- 托盘 / 显示

    def toggle_visible(self):
        self.setVisible(not self.isVisible())

    def setVisible(self, visible: bool):
        super().setVisible(visible)
        if hasattr(self, "act_show"):
            self.act_show.setText("隐藏悬浮窗" if visible else "显示悬浮窗")

    def hide_to_tray(self):
        self.hide()
        if not self._tray_hint_shown and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage("文明6军师", "已隐藏到托盘，点图标可恢复，右键可退出。", make_icon(), 3000)
            self._tray_hint_shown = True

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_visible()

    def quit_app(self):
        self._quitting = True
        self.close()
        QApplication.quit()

    def _set_lite(self, on: bool):
        self.settings.setValue("lite", on)
        self.request_lite.emit(on)
        self.notify("省心模式已开启，下回合起只读基本数据" if on else "省心模式已关闭，恢复完整分析")

    def _set_auto_mark(self, on: bool):
        self.settings.setValue("map_pins", on)
        self.request_auto_mark.emit(on)

    def _reset_position(self):
        self.set_mini(False)
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(420, min(760, scr.height() - 80))
        self.move(scr.right() - 440, scr.top() + 60)
        self.show()

    # ---------------- 穿透 / 热键（Windows）

    @Slot(bool)
    def set_click_through(self, on: bool):
        if on == self.click_through:
            return
        self.click_through = on
        if IS_WIN:
            hwnd = int(self.winId())
            ex = _get_ex(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_NOACTIVATE
            ex = ex | WS_EX_TRANSPARENT if on else ex & ~WS_EX_TRANSPARENT
            _set_ex(hwnd, GWL_EXSTYLE, ex)
        else:
            self.setWindowFlag(Qt.WindowTransparentForInput, on)
            self.show()
        self.act_through.setChecked(on)  # 设置页的勾选框跟着它变（上面有相同状态直接返回，不会循环）
        if on:
            self.notify("鼠标穿透中，按 Ctrl+Shift+F1 解除", 86400)
        else:
            self._notice_until = 0.0
            self._show_conn()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if IS_WIN and not self._hotkeys_ok:
            hwnd = int(self.winId())
            mods = MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT
            # 逐个注册：一个被占用不影响另外两个
            taken = [name for hid, vk, name in ((HOTKEY_CLICK_THROUGH, VK_F1, "F1"), (HOTKEY_TOGGLE, VK_F2, "F2"),
                                                (HOTKEY_ASK, VK_F3, "F3"))
                     if not user32.RegisterHotKey(hwnd, hid, mods, vk)]
            self._hotkeys_ok = True
            if taken:
                self.notify(f"快捷键 Ctrl+Shift+{'、'.join(taken)} 被其他软件占用了，可以用托盘菜单代替", 12)
            _set_ex(hwnd, GWL_EXSTYLE, _get_ex(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE)

    def nativeEvent(self, event_type, message):
        if IS_WIN and event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                hid = msg.wParam
                if hid == HOTKEY_CLICK_THROUGH:
                    self.set_click_through(not self.click_through)
                elif hid == HOTKEY_TOGGLE:
                    self.toggle_visible()  # 隐藏后窗口句柄仍在，热键照常可用
                elif hid == HOTKEY_ASK:
                    self.set_ai_on(not self.ai_on)
                return True, 0
        return super().nativeEvent(event_type, message)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_press(e)

    def mouseMoveEvent(self, e):
        self._drag_move(e)

    # ---------------- 位置记忆

    def mouseReleaseEvent(self, _):
        self._drag_release()
        self._save_geometry()

    def _save_geometry(self):
        self.settings.setValue("pos", self.pos())
        self.settings.setValue("size", self._full_size if self.mini else self.size())

    def _fit_min(self):
        """字越大，窗口最窄也要跟着宽一点，不然标签和说明放不下。"""
        self.setMinimumSize(round(330 * max(1.0, theme.scale)), 260)

    def _restore_geometry(self):
        self._fit_min()
        pos, size, old = self.settings.value("pos"), self.settings.value("size"), self.settings.value("geometry")
        if isinstance(size, QSize) and isinstance(pos, QPoint):
            self.resize(size)
            self.move(pos)
        elif old:  # 旧版本存的位置
            self.restoreGeometry(old)
        else:
            self._reset_position()
        self._keep_on_screen()

    def _keep_on_screen(self):
        """防止停在已拔掉的副屏上，或者展开后底部跑出屏幕。"""
        r = self.frameGeometry()
        scr = next((s.availableGeometry() for s in QApplication.screens() if s.availableGeometry().intersects(r)), None)
        if scr is None:
            scr = QApplication.primaryScreen().availableGeometry()
            self.move(scr.right() - 440, scr.top() + 60)
            r = self.frameGeometry()
        if r.height() > scr.height():
            self.resize(self.width(), scr.height())
            r = self.frameGeometry()
        if r.bottom() > scr.bottom():
            self.move(r.x(), max(scr.top(), scr.bottom() - r.height()))

    def shutdown(self):
        """停掉后台线程，把和游戏的连接正常关上。可以重复调用。"""
        if not self.thread.isRunning():
            return
        self.worker.abort()
        QMetaObject.invokeMethod(self.worker, "stop", Qt.BlockingQueuedConnection)
        self.thread.quit()
        self.thread.wait(2000)

    def closeEvent(self, e):
        # 只有「退出」才真正关闭；其他关闭请求（如 Alt+F4）都隐藏到托盘
        if not self._quitting:
            e.ignore()
            self.hide_to_tray()
            return
        self._save_geometry()
        if IS_WIN:
            for hid in (HOTKEY_CLICK_THROUGH, HOTKEY_TOGGLE, HOTKEY_ASK):
                user32.UnregisterHotKey(int(self.winId()), hid)
        self.shutdown()
        self.tray.hide()
        super().closeEvent(e)
        self.closed.emit()
        if self.quit_on_close:
            QApplication.quit()


def main() -> None:
    steplog.capture()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # 隐藏到托盘时不退出
    app.setFont(QFont("Microsoft YaHei UI" if IS_WIN else "Noto Sans CJK SC", 10))
    w = Overlay()
    w.show()
    code = app.exec()
    logsync.finish()  # 窗口已经关了，在后台把最后一份记录传完
    sys.exit(code)


if __name__ == "__main__":
    main()
