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
from civ6_advisor.smoke import cut_texts  # noqa: E402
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


def settle():
    for _ in range(5):
        QCoreApplication.processEvents()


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
        for i in range(len(win.TABS)):
            win.set_tab(i)
            assert not win.grab().isNull()
            settle()
            assert cut_texts(win) == [], (name, win.TABS[i])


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
    monkeypatch.setattr(launcher.gc, "find_all_appoptions", lambda: [cfg])
    monkeypatch.setattr(launcher.gc, "game_running", lambda: False)
    w = launcher.Launcher()
    assert "准备好了" in w.ready.text() and w.ai_form.isHidden()
    w.auto_config.setChecked(False)
    assert "关掉了自动设置" in w.ready.text()
    monkeypatch.setattr(launcher.gc, "game_running", lambda: True)
    w.refresh_checks()
    assert w.btn_start.text() == "打开军师"
    w.timer.stop()


@pytest.fixture
def launch(app, tmp_path, monkeypatch):
    from civ6_advisor import launcher

    ini = str(tmp_path / "l.ini")
    monkeypatch.setattr(launcher, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(launcher.gc, "game_running", lambda: False)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(launcher.Launcher, "open_overlay", lambda self: opened.append("军师"))
    files, opened = [], []
    for name in ("Sid Meier's Civilization VI (Epic)", "Sid Meier's Civilization VI"):
        f = tmp_path / name / "AppOptions.txt"
        f.parent.mkdir()
        f.write_text("FullScreen 1\nWindowedBorderless 0\nEnableTuner 0\n", encoding="utf-8")
        files.append(f)
    monkeypatch.setattr(launcher.gc, "find_all_appoptions", lambda: files)
    w = launcher.Launcher()
    w.opened, w.files = opened, files
    w.show()
    yield w
    w.timer.stop()
    w.logs_timer.stop()


def test_start_button_works_for_every_edition(launch, monkeypatch):
    from civ6_advisor import launcher

    monkeypatch.setattr(launcher.gc, "launch_game", lambda: launch.opened.append("游戏") or True)
    launch.start_all()
    assert launch.opened == ["游戏", "军师"]
    assert launch.msg.text().count("EnableTuner: 0 → 1") == 1 and "正在启动文明6" in launch.msg.text()
    assert all("EnableTuner 1" in f.read_text(encoding="utf-8") for f in launch.files)  # 两个版本的设置都改好
    launch.refresh_checks()
    launch.restore_settings()
    assert all("EnableTuner 0" in f.read_text(encoding="utf-8") for f in launch.files)
    monkeypatch.setattr(launcher.gc, "launch_game", lambda: False)
    launch.start_all()
    assert "照平常的方式打开它" in launch.msg.text() and launch.opened[-1] == "军师"  # 找不到游戏也照样打开军师
    assert "steam" not in texts(launch).lower() and "sdk" not in texts(launch).lower()


def test_connecting_the_log_repository(launch, monkeypatch):
    import time

    from fakegithub import FakeGitHub

    from civ6_advisor import logsync

    def until(ok):
        end = time.time() + 5
        while time.time() < end and not ok():
            QCoreApplication.processEvents()
            time.sleep(.01)
        launch._show_logs_state()
        return ok()

    hub = FakeGitHub()
    monkeypatch.setattr(logsync, "API", hub.url)
    assert launch.logs_form.isHidden() and launch.btn_logs.text() == "设置"
    launch.btn_logs.click()
    click(launch, "1. 建仓库"), click(launch, "2. 生成令牌")
    assert launch.opened == [logsync.NEW_REPO, logsync.NEW_TOKEN]
    settle()
    assert cut_texts(launch) == []
    clip = QApplication.clipboard()
    clip.setText("随手复制的别的东西")
    click(launch, "3. 粘贴并连上")
    assert "没有令牌" in launch.logs_state.text() and clip.text() and logsync.current is None
    token = "github_pat_" + "a" * 30
    hub.tokens[token], hub.private = "write", False
    clip.setText(f" {token}\n")
    click(launch, "3. 粘贴并连上")
    assert clip.text() == ""  # 令牌不留在剪贴板里
    assert until(lambda: not logsync.current.ok) and "公开的" in launch.logs_state.text()
    assert not launch.btn_retry.isHidden() and not launch.logs_steps.isHidden()
    settle()
    assert cut_texts(launch) == []
    hub.private = True
    click(launch, "再试一次")  # 改成私有以后不用重新生成令牌
    assert until(lambda: logsync.current.repo) and launch.logs_steps.isHidden() and "已连上" in launch.logs_state.text()
    launch.btn_logs.click()
    assert launch.btn_logs.text() == "已连上"
    click(launch, "断开")
    assert logsync.current is None and not launch.settings.value("logs_token") and launch.btn_logs.text() == "设置"
    hub.close()


@pytest.fixture
def worker(app, monkeypatch, tmp_path):
    """后台线程的主角，时间由测试控制。tick(秒) 推进时间并轮询一次。"""
    from real_format import fake_game

    now = [1000.0]
    monkeypatch.setattr(ov.time, "time", lambda: now[0])
    monkeypatch.setattr(ov.coach.Tracker, "default", classmethod(lambda cls: ov.coach.Tracker()))
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    w = ov.GameWorker()
    w._io = ov.LoopThread()
    w._game = fake_game()
    w.conn = w._game.conn
    w.conn.data["extras"].append("DEDON|COMMEMORATION_INFRASTRUCTURE")
    w.said, w.got, w.told, w.offs = [], [], [], []
    w.status.connect(w.said.append)
    w.notice.connect(w.told.append)
    w.updated.connect(lambda s, f: w.got.append((s, f)))
    w.skips_changed.connect(w.offs.append)

    def tick(sec=3.0, times=1):
        for _ in range(times):
            now[0] += sec
            w._tick()

    w.go = tick
    yield w
    w._io.close()


def set_turn(w, n):
    w.conn.turn = n
    first = w.conn.data["overview"][0].split("|")
    w.conn.data["overview"][0] = "|".join([str(n), *first[1:]])


def reads(w):
    return [k for k, _ in w.conn.sent]


def test_worker_waits_for_the_players_turn(worker):
    """不是玩家回合时不读；轮到玩家、稳定一会儿后读一次；读到一半结束回合就作废重来。"""
    w = worker
    real, w.conn.turn = w.conn.turn, -1
    w.go()
    assert "等待进入对局" in w.said[-1]
    w.conn.turn = real
    w.go(times=6)
    assert [s.overview.turn for s, _ in w.got] == [60]
    w.conn.my_turn = False
    set_turn(w, 61)
    n = len(w.conn.sent)
    w.go(times=3)
    assert len(w.conn.sent) == n and "其他文明" in w.said[-1]
    w.conn.my_turn = True
    answer = w.conn._answer

    def ends_turn(code):
        out = answer(code)
        w.conn.my_turn = len(w.conn.sent) < n + 4
        return out

    w.conn._answer = ends_turn
    w.go(times=2)
    assert "回合结束了" in w.said[-1] and len(w.got) == 1
    w.conn._answer, w.conn.my_turn = answer, True
    w.go(times=3)
    assert [s.overview.turn for s, _ in w.got] == [60, 61]


def test_another_save_on_the_same_turn_is_read_again(worker):
    w = worker
    w.go(times=6)
    assert len(w.got) == 1
    w.conn.seed = "别的一局"  # 直接读了另一个存档，回合数碰巧一样
    w.go(times=4)
    assert len(w.got) == 2
    real, w.conn.turn = w.conn.turn, -1  # 回主菜单再进来
    w.go()
    w.conn.turn = real
    w.go(times=6)
    assert len(w.got) == 3


def test_worker_waits_until_the_game_is_idle(worker):
    w = worker
    w.go(times=6)
    set_turn(w, 61)
    w.conn.core_busy = 99  # 刚开始回合，游戏还在忙
    w.go(1.0, times=5)
    assert len(w.got) == 1
    w.conn.core_busy = 0
    w.go(1.0, times=3)
    assert len(w.got) == 2
    set_turn(w, 62)
    w.conn.core_busy = 10**6  # 一直说自己在忙：最多等十几秒，不能永远不读
    w.go(1.0, times=11)
    assert len(w.got) == 2


def test_advice_disappears_when_the_player_deals_with_it(worker):
    """玩家给空闲城市选好了生产：不用等下回合，也不用点「处理好了」。"""
    w = worker
    w.go(times=6)
    assert [f for f in w.got[-1][1] if f.tag == "production"]  # 长沙空着
    n = len(w.conn.sent)
    w.go(times=3)
    assert set(reads(w)[n:]) == {"sync"}  # 没动手就只看指纹
    w.conn.data["cities"][0] = w.conn.data["cities"][0].replace("|nothing|0|", "|BUILDING_LIBRARY|8|")
    w.conn.data["sync"][0] = "SYNC|cities|65536:9,131073:7"
    n = len(w.conn.sent)
    w.go(times=4)
    assert len(w.got) == 2
    done = set(reads(w)[n:])
    assert {"cities", "overview"} <= done and not done & {"diplomacy", "facts", "rivals", "extras", "policies"}
    sit, findings = w.got[-1]
    assert sit.cities[0].currently_building == "BUILDING_LIBRARY" and sit.cities[0].amenities == -3  # 校正只做一次
    assert not [f for f in findings if f.tag == "production"]


def test_worker_waits_for_the_player_to_stop_clicking(worker):
    w = worker
    w.go(times=6)
    for i in range(5):  # 每次看都不一样：还在操作
        w.conn.data["sync"][1] = f"SYNC|tech|{i}:1"
        w.go(1.0)
    assert len(w.got) == 1
    w.go(times=3)
    assert len(w.got) == 2


def test_a_read_that_keeps_failing_is_not_retried_forever(worker):
    w = worker
    w.conn.broken = {"overview"}
    w.go(times=12)
    assert reads(w).count("overview") == ov.MAX_FAILS and "下回合再试" in w.said[-1]
    w.conn.broken = set()
    w.refresh()  # 玩家点「刷新」可以马上再来
    assert len(w.got) == 1


def test_read_that_drops_the_game_is_skipped_from_then_on(worker):
    from civ6_advisor.link import ConnectionLost

    w = worker
    answer = w.conn._answer

    def drops(code):
        out = answer(code)
        if w.conn.sent[-1][0] == "diplomacy":
            w.conn.lost_reads.append("外交")
            raise ConnectionLost("外交")
        return out

    w.conn._answer = drops
    w.go(times=5)
    assert "未连接" in w.said[-1] and w.offs[-1] == ["外交"] and "外交" in w.told[-1]
    n = len(w.conn.sent)
    w.go(times=6)  # 重新连上以后照常读，只少这一项
    assert "diplomacy" not in reads(w)[n:] and w.got[-1][0].skipped == ["外交"]
    w.conn._answer = answer
    w.restore_skips()
    assert w.offs[-1] == [] and w.got[-1][0].skipped == []


def test_quitting_does_not_wait_for_the_whole_read(worker):
    import threading

    w = worker
    slow = ov.collect_situation

    async def forever(*a, **kw):
        await __import__("asyncio").sleep(60)

    ov.collect_situation = forever
    try:
        t = threading.Timer(0.3, w.abort)
        t.start()
        w.go(times=5)  # 卡在读取里，被 abort 打断
        assert w._stopping and w.got == []
    finally:
        ov.collect_situation = slow
