"""悬浮窗：界面能搭起来，各个按钮和状态切换正确（离屏运行）。"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from civ6_advisor import overlay as ov  # noqa: E402
from civ6_advisor import teach, theme  # noqa: E402
from civ6_advisor.mock import mock_situation  # noqa: E402
from civ6_advisor.mute import Mutes, key  # noqa: E402
from civ6_advisor.rules import Finding, Priority, analyze  # noqa: E402
from civ6_advisor.widgets import AdviceRow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr(ov, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(ov.steplog, "last_unfinished", lambda: None)
    monkeypatch.setattr(ov.teach.Classroom, "default", classmethod(lambda cls: teach.Classroom()))
    monkeypatch.setattr(ov.coach.Tracker, "default", classmethod(lambda cls: ov.coach.Tracker()))
    monkeypatch.setattr(ov.GameWorker, "_tick", lambda self: None)  # 不去连真实游戏
    w = ov.Overlay(quit_on_close=False)
    w.show()
    w._notice_until = 0.0  # 离屏窗口注册不了快捷键，忽略那条提示
    yield w
    w.quit_on_close = False
    w._quitting = True
    w.close()
    theme.set_scale("标准")


def feed(w, sit=None):
    sit = sit or mock_situation()
    w.on_update(sit, analyze(sit))
    QCoreApplication.processEvents()
    return sit


def rows(w):
    lay = w.list_layout
    return [lay.itemAt(i).widget() for i in range(lay.count()) if isinstance(lay.itemAt(i).widget(), AdviceRow)]


def texts(widget):
    return "\n".join(x.text() for x in widget.findChildren(QLabel) if not x.isHidden())


def click(widget, text):
    b = next(b for b in widget.findChildren(QPushButton) if b.text() == text)
    b.click()
    QCoreApplication.processEvents()


def test_empty_state_explains_how_to_connect(win):
    win.on_conn("未连接文明6（需进入对局并开启 Tuner）")
    QCoreApplication.processEvents()
    t = texts(win.scroll)
    assert "还没连上文明6" in t and "用启动器打开" in t


def test_urgent_things_come_first_and_first_one_is_open(win):
    feed(win)
    r = rows(win)
    assert 1 <= len(r) <= ov.MAX_FIRST  # 不要紧的默认收起
    assert r[0].finding.priority == Priority.URGENT and r[0].property("open")
    assert all(x.finding.priority <= Priority.HIGH for x in r)
    assert win.title.text() == "第 68 回合"


def test_done_hides_this_turn_only(win):
    sit = feed(win)
    f = rows(win)[0].finding
    click(rows(win)[0], "处理好了")
    assert key(f) not in {key(x.finding) for x in rows(win)}
    assert rows(win)[0].property("open")  # 自动展开下一条
    nxt = mock_situation()
    nxt.overview.turn = sit.overview.turn + 1
    feed(win, nxt)
    assert key(f) in {key(x.finding) for x in rows(win)}  # 问题还在，下回合会再提


def test_mute_rules():
    m = Mutes()
    f = Finding(Priority.HIGH, "经济", "金币已经囤了 5 回合（300）", "")
    m.snooze(f, 10)
    same = Finding(Priority.HIGH, "经济", "金币已经囤了 6 回合（320）", "")
    assert m.visible([same], 11) == [] and m.visible([same], 20) == [same]
    worse = Finding(Priority.URGENT, "经济", "金币已经囤了 6 回合（320）", "")
    assert m.visible([worse], 11) == [worse]  # 变紧急了就重新提醒
    m.snooze(worse, 30)
    assert m.visible([worse], 31) == [worse]  # 紧急的事最多藏一回合


def test_new_badge_only_for_new_items(win):
    sit = feed(win)
    assert win._new_keys == set()  # 刚打开时不要满屏「新」
    nxt = mock_situation()
    nxt.overview.turn = sit.overview.turn + 1
    extra = Finding(Priority.HIGH, "外交", "有人宣战", "x")
    win.on_update(nxt, analyze(nxt) + [extra])
    assert win._new_keys == {key(extra)}


def test_loading_an_older_save_forgets_mutes(win):
    feed(win)
    click(rows(win)[0], "处理好了")
    old = mock_situation()
    old.overview.turn = 20
    feed(win, old)
    assert not win.mutes._until


def test_mini_mode_shows_the_top_thing_and_restores_size(win):
    feed(win)
    win.resize(430, 700)
    win.set_mini(True)
    assert win.height() < 100 and win.mini_title.text() == rows(win)[0].finding.title
    win.set_mini(False)
    assert win.width() == 430 and win.height() > 400


def test_notice_is_not_overwritten_by_polling(win):
    feed(win)
    win.notify("已复制")
    win.on_conn("已连接 09:21")
    assert win.status.text() == "已复制"


def test_disconnect_says_the_content_is_old(win):
    feed(win)
    win.on_conn("未连接文明6")
    assert "第 68 回合的内容" in win.status.text()


def test_settings_checkbox_and_tray_stay_in_sync(win):
    win.act_lite.setChecked(True)
    box = next(c for c in win.findChildren(ov.Check) if c.text() == "省心模式")
    assert box.isChecked()
    box.setChecked(False)
    assert not win.act_lite.isChecked()


def test_every_font_size_renders(win):
    feed(win)
    for name in theme.SCALES:
        win.set_font(name)
        for i in range(4):
            win.set_tab(i)
            assert not win.grab().isNull()


def test_city_tab_agrees_with_the_buy_advice(win):
    sit = feed(win)
    from civ6_advisor.production import city_overview

    r = next(r for r in city_overview(sit) if r.idle)
    f = next(f for f in win.findings if f.tag == "production")
    assert r.bought and f"花 {r.bought[1].gold_cost} 金买" in f.action
    assert all(p.item != r.bought[1].item_name for p in r.picks)


def test_ai_without_key_explains(win, monkeypatch):
    monkeypatch.setattr(ov.llm, "is_configured", lambda: False)
    win.set_ai_on(True)
    assert not win.ai_on and "API Key" in win.status.text() and win.ai.isHidden()


def test_through_mode_can_be_undone(win):
    win.set_click_through(True)
    assert "解除" in win.status.text() and win.act_through.isChecked()
    win.set_click_through(False)
    assert not win.act_through.isChecked() and not win.testAttribute(Qt.WA_TransparentForMouseEvents)


def test_launcher_builds(app, tmp_path, monkeypatch):
    from civ6_advisor import launcher

    ini = str(tmp_path / "l.ini")
    monkeypatch.setattr(launcher, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    cfg = tmp_path / "AppOptions.txt"
    cfg.write_text("FullScreen 1\nEnableTuner 0\n", encoding="utf-8")
    monkeypatch.setattr(launcher.gc, "find_appoptions", lambda: cfg)
    monkeypatch.setattr(launcher.gc, "game_running", lambda: False)
    monkeypatch.setattr(launcher.gc, "find_sdk", lambda: "x")
    w = launcher.Launcher()
    assert "准备好了" in w.ready.text() and w.ai_form.isHidden()
    w.auto_config.setChecked(False)
    assert "关掉了自动设置" in w.ready.text()
    monkeypatch.setattr(launcher.gc, "game_running", lambda: True)
    w.refresh_checks()
    assert w.btn_start.text() == "打开军师"
    w.timer.stop()


def test_worker_waits_for_the_players_turn(app, monkeypatch):
    """不是玩家回合时不读；轮到玩家、稳定几秒后读一次；读到一半结束回合就作废重来。"""
    from civ6_advisor.guard import TurnBusy

    now = [1000.0]
    monkeypatch.setattr(ov.time, "time", lambda: now[0])
    monkeypatch.setattr(ov.coach.Tracker, "default", classmethod(lambda cls: ov.coach.Tracker()))
    w = ov.GameWorker()
    w._loop = ov.asyncio.new_event_loop()
    state = {"tick": (68, True), "reads": 0, "busy": False}

    class Game:
        async def tick(self):
            return state["tick"]

    async def collect(game, extras=True, lite=False):
        state["reads"] += 1
        if state["busy"]:
            raise TurnBusy
        sit = mock_situation()
        sit.overview.turn = state["tick"][0]
        return sit

    monkeypatch.setattr(ov, "collect_situation", collect)
    w._game = Game()
    said, got = [], []
    w.status.connect(said.append)
    w.updated.connect(lambda s, f: got.append(s.overview.turn))

    def tick(sec=3.0):
        now[0] += sec
        w._tick()

    state["tick"] = None
    tick()
    assert "等待进入对局" in said[-1]
    state["tick"] = (68, True)
    for _ in range(6):
        tick()
    assert got == [68]
    state["tick"] = (69, False)
    for _ in range(3):
        tick()
    assert state["reads"] == 1 and "其他文明" in said[-1]
    state["tick"], state["busy"] = (69, True), True
    tick(), tick()
    assert "回合结束了" in said[-1] and w._game is not None  # 连接还在
    state["busy"] = False
    for _ in range(3):
        tick()
    assert got == [68, 69]
    w._loop.close()
