"""每次运行的完整记录：内容够查问题，不带隐私，死机了也能补上。"""

import asyncio
import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest
from real_format import fake_game
from simgame import FakeTuner, SimGame

from civ6_advisor import gameconfig, link, runlog, steplog
from civ6_advisor.game import ReadOnlyGame, collect_situation
from civ6_advisor.link import GameLink
from civ6_advisor.rules import RULES, analyze
from civ6_advisor.skips import Skips

INFO = {"省心模式": "关", "流派": "没开"}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(steplog, "DIR", tmp_path)
    monkeypatch.setattr(steplog, "LOG_FILE", tmp_path / "steps.log")
    monkeypatch.setattr(steplog, "_fh", None)
    monkeypatch.setattr(steplog, "last_crash", "")
    monkeypatch.setattr(gameconfig, "find_appoptions", lambda: None)
    yield tmp_path
    if steplog._fh is not None:
        steplog._fh.close()  # Windows 上不关掉就删不了临时文件夹


def read_game():
    game = fake_game()
    sit = asyncio.run(collect_situation(game))
    return game, sit, analyze(sit)


def test_record_has_what_i_need_to_debug():
    game, sit, findings = read_game()
    rec = runlog.RunLog()
    rec.begin()
    rec.saw(sit, findings)
    assert rec.save(INFO, game, sit, findings)
    text = rec.path.read_text(encoding="utf-8")
    assert text.splitlines()[1] == "概要：中国 第 60 回合，还在运行"
    assert "第 60 回合（" in text and findings[0].title in text  # 当时给了什么建议
    assert "\n  65536|长沙|20,14|" in text  # 读到的原文
    assert f"军师启动 {rec.id}" in text and "civ6-advisor" in text and "省心模式：关" in text


def test_scrub_removes_keys_and_user_names(monkeypatch):
    monkeypatch.setenv("CIV6_LLM_API_KEY", "my-own-key-123")
    token = "github_pat_11ABCDEFG0123456789_abcdefghij"
    text = runlog.scrub(f"{token} my-own-key-123 sk-0123456789abcdef secret-x C:\\Users\\张三 李四\\Documents\\My Games "
                        "C:\\\\Users\\\\bob\\\\x D:/Users/bob/y /home/claude/z /Users/amy/Library", ("secret-x",))
    for bad in (token, "my-own", "sk-0123", "secret-x", "张三", "李四", "bob", "claude", "amy"):
        assert bad not in text
    assert "\\Documents\\My Games" in text and "/Library" in text
    assert runlog.scrub("UNIT_BUILDER task-force sk-1") == "UNIT_BUILDER task-force sk-1"


def test_a_run_that_did_nothing_is_not_kept(home):
    rec = runlog.RunLog()
    rec.begin()
    assert not rec.save(INFO) and not rec.path.exists()
    rec.wanted = True  # 玩家点了「现在存一次」
    assert rec.save(INFO)
    rec.trouble("读取出错")
    assert rec.save(INFO) and "没进对局，出过 1 次问题" in rec.path.read_text(encoding="utf-8")


def test_power_cut_is_filled_in_next_time():
    game, sit, findings = read_game()
    rec = runlog.RunLog()
    rec.begin()
    rec.saw(sit, findings)
    rec.save(INFO, game, sit, findings)
    steplog.note("记录存好以后又发生的事")
    steplog._write("→ 对手情报")  # 然后就断电了
    path = runlog.rescue(rec.folder, "Fatal Python error: Segmentation fault")
    text = path.read_text(encoding="utf-8")
    assert path == rec.path and "没有正常结束" in text.splitlines()[1] and "Segmentation fault" in text
    assert "记录存好以后又发生的事" in text and text.rstrip().endswith("→ 对手情报")
    assert "\n  65536|长沙|" in text  # 原来的内容还在
    steplog.note("军师退出")
    assert runlog.rescue(rec.folder) is None  # 正常结束的不用补


def test_died_during_the_very_first_read(home):
    steplog.note("军师启动 2026-12-25/090000")
    for x in ("→ 概况", "✓ 概况 5ms 9行", "→ 城市"):
        steplog._write(x)
    path = runlog.rescue(home / "runs")
    assert path.name == "090000.txt" and "第一回合还没读完" in path.read_text(encoding="utf-8")


def test_old_records_are_cleaned_up(home):
    for d in range(1, 6):
        for i in range(10):
            runlog.write(home / f"runs/2026-12-0{d}/10000{i}.txt", "x")
    runlog.prune(home / "runs")
    left = runlog.all_runs(home / "runs")
    assert len(left) == runlog.KEEP_RUNS and left[0].parent.name == "2026-12-03"
    assert not (home / "runs/2026-12-01").exists()


OLD = """<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='Application Error'/>
<EventID Qualifiers='0'>1000</EventID><TimeCreated SystemTime='2026-12-25T03:21:07.123456700Z'/></System><EventData>
<Data>CivilizationVI.exe</Data><Data>1.0.12.68</Data><Data>65a1b2c3</Data><Data>GameCore_XP2_FinalRelease.dll</Data><Data>1.0.12.68</Data>
<Data>65a1b2c4</Data><Data>c0000005</Data><Data>00000000003a1f20</Data><Data>4e8</Data></EventData></Event>"""
NEW = OLD.replace("<Data>", "<Data Name='X'>").replace("CivilizationVI.exe", "CivilizationVI_DX12.exe")


def test_windows_crash_records_are_understood():
    other = OLD.replace("CivilizationVI.exe", "notepad.exe")
    got = runlog.parse_events(OLD + other + NEW)
    assert len(got) == 2 and got[1].split()[1] == "CivilizationVI_DX12.exe"
    assert "GameCore_XP2_FinalRelease.dll" in got[0] and "c0000005" in got[0] and "00000000003a1f20" in got[0]
    hang = OLD.replace("Application Error", "Application Hang")
    assert "没有响应" in runlog.parse_events(hang)[0]
    assert runlog.parse_events("") == []


@pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 有事件日志")
def test_windows_event_log_can_be_queried():
    import subprocess

    r = subprocess.run(["wevtutil", "qe", "Application", "/c:1", "/f:xml"], capture_output=True, timeout=20)
    assert r.returncode == 0 and b"<Event" in r.stdout
    assert runlog.crash_events(3600) == []


def test_losing_the_game(monkeypatch):
    rec = runlog.RunLog()
    monkeypatch.setattr(gameconfig, "game_running", lambda: False)
    monkeypatch.setattr(runlog, "crash_events", lambda s: [])
    rec.after_loss()
    assert rec.troubles == []  # 玩家自己关了游戏，不算出问题
    rec.after_loss("外交")
    assert "正在读「外交」" in rec.troubles[-1]
    monkeypatch.setattr(runlog, "crash_events", lambda s: ["CivilizationVI.exe 崩溃"])
    rec.after_loss()
    assert "游戏崩溃过" in rec.summary(runlog.QUIT) and "CivilizationVI.exe 崩溃" in rec.compose(INFO)


def test_dump_files_are_noticed(home, monkeypatch):
    opts = home / "Sid Meier's Civilization VI/AppOptions.txt"
    (opts.parent / "Dumps").mkdir(parents=True)
    (home / "CrashDumps").mkdir()
    for f, when in (("Sid Meier's Civilization VI/Dumps/Civ6_1.dmp", 0), ("CrashDumps/CivilizationVI.exe.4242.dmp", 0),
                    ("CrashDumps/CivilizationVI.exe.1.dmp", 1000), ("Sid Meier's Civilization VI/UserOptions.txt", 0)):
        (home / f).write_bytes(b"x" * 4096)
        if when:
            os.utime(home / f, (when, when))  # 以前留下的
    monkeypatch.setattr(gameconfig, "find_appoptions", lambda: opts)
    monkeypatch.setenv("LOCALAPPDATA", str(home))
    got = runlog.crash_files(time.time() - 60)
    assert len(got) == 2 and "Dumps/Civ6_1.dmp（4 KB）" in got[0] and "4242" in got[1]


def test_lua_log_only_from_this_run(home, monkeypatch):
    opts = home / "Sid Meier's Civilization VI (Epic)/AppOptions.txt"
    (opts.parent / "Logs").mkdir(parents=True)
    log = opts.parent / "Logs/Lua.log"
    log.write_text("\n".join(f"[{i}] 第 {i} 行" for i in range(9000)), encoding="utf-8")
    monkeypatch.setattr(gameconfig, "find_appoptions", lambda: opts)
    got = runlog.lua_log(time.time() - 60)
    assert len(got) == runlog.LUA_LINES and got[-1].endswith("第 8999 行")
    os.utime(log, (1, 1))
    assert runlog.lua_log(time.time() - 60) == []


def test_broken_rule_leaves_a_trace_in_the_log(monkeypatch):
    import logging

    h = steplog._Warnings(logging.WARNING)
    logging.getLogger("civ6_advisor").addHandler(h)

    def bad_rule(sit):
        return [1 / 0]

    try:
        monkeypatch.setattr(sys.modules["civ6_advisor.rules"], "RULES", [*RULES, bad_rule])
        _, sit, _ = read_game()
    finally:
        logging.getLogger("civ6_advisor").removeHandler(h)
    line = next(ln for ln in steplog.lines() if "bad_rule" in ln)
    assert "division by zero" in line and "test_runlog.py:" in line  # 错在哪一行


# ------------------------------------------------------------------ 用记录还原局面


spec = importlib.util.spec_from_file_location("replay", Path(__file__).parents[1] / "scripts/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def say(findings):
    return [(f.priority, f.title, f.detail, f.action) for f in findings]


def test_a_record_can_be_replayed(monkeypatch):
    """用模拟的游戏读几回合，存成记录，再从记录里还原：局势和建议要一模一样。"""
    monkeypatch.setattr(link, "GAP_MIN", 0.0)
    monkeypatch.setattr(link, "GAP_MAX", 0.0)

    async def play():
        sim = SimGame()
        async with FakeTuner(sim) as t:
            game = ReadOnlyGame(conn=GameLink("127.0.0.1", t.port), skips=Skips())
            for turn in (60, 61, 62):  # 探索度、对手情报不是每回合都读：还原时要用对新旧
                sim.do(f"TURN = {turn} SIM.cities[2].item = {turn} == 62 and 'nothing' or 'UNIT_BUILDER'")
                await game.tick()
                sit = await collect_situation(game)
            rec = runlog.RunLog()
            rec.saw(sit, findings := analyze(sit))
            text = rec.compose(INFO, game, sit, findings)
            await game.close()
            return text, sit, findings

    text, sit, findings = asyncio.run(play())
    again, found, missing = asyncio.run(replay.replay(text))
    assert missing == [] and say(found) == say(findings)
    assert again.overview == sit.overview and again.cities == sit.cities and again.production_options == sit.production_options


def test_replay_with_changed_code_uses_the_old_output():
    game, sit, findings = read_game()
    text = runlog.RunLog().compose(INFO | {"跳过不读": "外交"}, game, sit, findings)
    key = next(k for k, (label, _) in game.conn.raw.items() if label == "单位")
    again, found, missing = asyncio.run(replay.replay(text.replace(key, "00000000")))
    assert missing == ["单位（代码改过，用的是旧输出）"] and len(again.units) == len(sit.units)
    assert again.skipped == ["外交"]
