"""整个悬浮窗连着假的游戏跑一局：主菜单 → 进对局 → 读 → 玩家动手 → 下一回合 → 退出。"""

import asyncio
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from simgame import SimGame, TunerThread  # noqa: E402

from civ6_advisor import logsync, runlog, steplog, teach, theme  # noqa: E402
from civ6_advisor import overlay as ov  # noqa: E402


@pytest.fixture
def play(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    monkeypatch.setattr(steplog, "LOG_FILE", tmp_path / "steps.log")
    monkeypatch.setattr(steplog, "DIR", tmp_path)
    monkeypatch.setattr(steplog, "REPORT_FILE", tmp_path / "report.txt")
    monkeypatch.setattr(steplog, "_fh", None)
    ini = str(tmp_path / "s.ini")
    monkeypatch.setattr(ov, "QSettings", lambda *a: QSettings(ini, QSettings.IniFormat))
    monkeypatch.setattr(ov.teach.Classroom, "default", classmethod(lambda cls: teach.Classroom()))
    monkeypatch.setattr(ov.coach.Tracker, "default", classmethod(lambda cls: ov.coach.Tracker()))
    for k, v in {"POLL_SECONDS": .05, "SOON_SECONDS": .02, "NEW_TURN_SETTLE": .1, "IDLE_SETTLE": .05, "FIRST_CONNECT_SETTLE": .1,
                 "SYNC_GAP": .05}.items():
        monkeypatch.setattr(ov, k, v)
    from civ6_advisor import link

    monkeypatch.setattr(link, "MENU_GAP_MIN", .1)
    monkeypatch.setattr(link, "GAP_MIN", 0.0)
    monkeypatch.setattr(link, "GAP_MAX", 0.0)
    game = SimGame()
    game.states = SimGame.MENU
    tuner = TunerThread(game, chunk=True, noise=True)
    monkeypatch.setenv("CIV6_PORT", str(tuner.port))
    w = ov.Overlay(quit_on_close=False)
    w.show()

    def until(ok, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            QCoreApplication.processEvents()
            if ok():
                return True
            time.sleep(.01)
        return False

    yield w, game, tuner, until
    w._quitting = True
    w.close()
    tuner.close()
    theme.set_scale("标准")
    app.processEvents()


def test_a_whole_session(play):
    w, game, tuner, until = play
    assert until(lambda: "等待进入对局" in w._conn)
    game.states = SimGame.PLAY
    assert until(lambda: w.sit is not None), w._conn
    assert w.sit.errors == [] and w.title.text() == "第 60 回合"
    assert any(f.tag == "production" and f.city_id == 65536 for f in w.findings)
    # 玩家给长沙选好生产：那条建议自己消失
    tuner.call(lambda t: game.do("SIM.cities[1].item = 'BUILDING_WALLS'"))
    assert until(lambda: w.sit.cities[0].currently_building == "BUILDING_WALLS")
    assert not any(f.tag == "production" and f.city_id == 65536 for f in w.findings)
    # 点「看位置」：镜头移过去
    w.request_focus.emit([ov.Plot(12, 21, "city")])
    assert until(lambda: tuner.call(lambda t: game.g.SIM.look) == "12,21")
    # 结束回合：别的文明行动时一条查询都不发，只问轮到谁
    tuner.call(lambda t: game.do("ACTIVE = false"))
    assert until(lambda: "其他文明" in w._conn)
    tuner.call(lambda t: game.log.clear())
    time.sleep(.4)
    asked = tuner.call(lambda t: [c for _, c in game.log])
    assert asked and all("TICK|" in c for c in asked)
    tuner.call(lambda t: game.do("TURN, ACTIVE = 61, true"))
    assert until(lambda: w.sit.overview.turn == 61)
    # 读档回到前面：缓存作废，Lua 环境编号也变了
    def load(t):
        game.do("TURN, SEED = 12, 99")
        game.states = ["Main State", "Mods", "InGame", "GameCore_Tuner"]

    tuner.call(load)
    assert until(lambda: w.sit.overview.turn == 12)
    assert w.sit.errors == [] and tuner.tuner.connections == 1
    # 退出：连接正常关闭
    w._quitting = True
    w.close()
    assert until(lambda: tuner.tuner.clean == 1, 5) and tuner.tuner.reset == 0 and tuner.tuner.overlaps == 0
    assert game.cost()["writes"] == 0
    log = steplog.LOG_FILE.read_text(encoding="utf-8")
    assert "✓ 移动镜头" in log and "军师退出" in log and "✓ 城市" in log and "回合" not in [x.split()[-3] for x in log.splitlines() if "✓" in x]


def test_game_crash_then_restart(play):
    """读到一半游戏没了：说清楚、记下是哪一项；游戏重开以后自动连上，跳过那一项。"""
    w, game, tuner, until = play
    game.states = SimGame.PLAY

    def crash(t):
        t.drop_on = "GetDiplomaticModifiers"

    tuner.call(crash)
    assert until(lambda: w.worker._game is not None and "外交" in w.worker._game.skips)
    assert until(lambda: w.sit is not None)
    assert w.sit.skipped == ["外交"] and w.sit.diplomacy == [] and tuner.tuner.connections == 2
    assert not w.skip_box.isHidden() and "外交" in w.skip_text.text()
    w.request_restore_skips.emit()
    assert until(lambda: w.sit.diplomacy != [])
    assert w.skip_box.isHidden()
    w.export_report()
    text = steplog.REPORT_FILE.read_text(encoding="utf-8")
    assert "✗ 外交 ConnectionLost" in text and "断过 1 次" in text and "1.0.12.sim" in text
    assert "[城市 #" in text and "\n  65536|长沙|" in text and "城市：" in text  # 原文、耗时
    assert "C:\\Games" not in text


def test_records_reach_github_and_can_be_replayed(play, monkeypatch):
    """闪退以后的完整一圈：玩 → 游戏崩溃 → 记录自己传上去 → 我拿那份记录还原出当时的局面。"""
    from fakegithub import FakeGitHub
    from test_runlog import replay

    w, game, tuner, until = play
    hub = FakeGitHub()
    monkeypatch.setattr(logsync, "API", hub.url)
    monkeypatch.setattr(ov, "CRASH_SETTLE", .2)
    monkeypatch.setattr(runlog, "crash_events", lambda s: ["CivilizationVI.exe 崩溃，出错的模块 X.dll"])
    logsync.start("github_pat_good")
    name = w.worker.record.id + ".txt"
    game.states = SimGame.PLAY
    assert until(lambda: "第 60 回合（" in hub.files.get(name, "")), hub.commits  # 读完第一回合就传
    tuner.call(lambda t: setattr(t, "drop_on", "GetTechRecommendations"))
    tuner.call(lambda t: game.do("TURN = 61"))
    assert until(lambda: "X.dll" in hub.files[name])  # 断开后自己查原因，马上传
    assert "当时正在读「游戏顾问」" in hub.files[name] and "游戏崩溃过" in hub.commits[-1][1]
    assert until(lambda: w.sit.overview.turn == 61)  # 游戏重开，接着玩
    w._quitting = True
    w.close()
    logsync.finish(5)
    assert "正常退出" in hub.files[name].splitlines()[1] and hub.files[name] == w.worker.record.path.read_text(encoding="utf-8")
    first = next(m for _, m in hub.commits if "第 60 回合" in m)
    assert first == "中国 第 60 回合，还在运行"
    hub.close()
    again, found, missing = asyncio.run(replay.replay(hub.files[name]))
    assert missing == [] and again.cities == w.sit.cities and again.overview == w.sit.overview and again.skipped == ["游戏顾问"]
    assert {f.title for f in found} <= {f.title for f in w.findings}  # 只少了要跨回合才看得出来的那几条
