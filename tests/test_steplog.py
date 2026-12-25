"""步骤日志：每次读取前后落盘；最后一步没完成能被识别；诊断报告包含日志。"""

import importlib
import os
import subprocess
import sys

import pytest


@pytest.fixture
def sl(tmp_path, monkeypatch):
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    import civ6_advisor.steplog as m

    return importlib.reload(m)


def test_log_and_unfinished(sl):
    with sl.step("城市"), sl.timed(sl.label_of("print(1)")) as rec:
        rec.lines = 2
    with pytest.raises(RuntimeError), sl.timed(sl.label_of("-- 注释\nUI.LookAtPlot(p)")):
        raise RuntimeError("boom")
    text = sl.LOG_FILE.read_text(encoding="utf-8")
    assert "→ 城市" in text and "✓ 城市" in text and "2行" in text
    assert "✗ Lua: UI.LookAtPlot(p) RuntimeError: boom" in text
    assert sl.last_unfinished() is None
    sl._write("→ 对手情报")  # 模拟崩溃：只有开始没有结束
    assert sl.last_unfinished() == "对手情报"
    body = sl.report({"AI 军师": "关"})
    assert "最后一步没有完成：对手情报" in body and "AI 军师：关" in body
    sl.note("军师启动")
    assert sl.last_unfinished() is None


def test_report_says_how_long_each_read_takes(sl):
    for cid in (65536, 131073):
        with sl.step(f"可造列表({cid})"), sl.timed(sl.label_of("x")):
            pass
    body = sl.report({})
    assert "可造列表：2 次，平均" in body and "65536)：" not in body  # 不同城市算同一项


def test_every_line_reaches_the_disk_at_once(sl):
    sl.note("一")
    assert "一" in sl.LOG_FILE.read_text(encoding="utf-8")  # 还没关文件就能读到：进程崩溃不会丢


def test_log_does_not_grow_forever(sl, monkeypatch):
    monkeypatch.setattr(sl, "MAX_BYTES", 4000)
    monkeypatch.setattr(sl, "KEEP_LINES", 20)
    for i in range(400):
        sl.note(f"第 {i} 行")
    lines = sl.LOG_FILE.read_text(encoding="utf-8").splitlines()
    assert len(lines) < 200 and lines[-1].endswith("第 399 行")


def run(home, code):
    """在另一个进程里跑：capture() 会接管全局的错误处理。"""
    env = os.environ | {"CIV6_ADVISOR_HOME": str(home), "PYTHONPATH": os.pathsep.join(sys.path), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-c", "from civ6_advisor import steplog; steplog.capture()\n" + code], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def test_errors_in_the_packaged_app_are_not_lost(tmp_path):
    """打包成 exe 没有控制台：程序自己的警告、没人处理的错误、崩溃都要留在日志里。"""
    run(tmp_path, """
import logging, sys, threading
logging.getLogger("civ6_advisor.coach").warning("保存失败: %s", "磁盘满")
def work(): {}["线程里的错"]
t = threading.Thread(target=work); t.start(); t.join()
sys.stderr = None
raise ValueError("主程序的错\\n第二行")
""")
    text = (tmp_path / "steps.log").read_text(encoding="utf-8")
    assert "[coach] 保存失败: 磁盘满" in text
    assert "KeyError: '线程里的错'" in text and " work" in text  # 错在哪个函数
    assert "ValueError: 主程序的错 第二行" in text  # 一条占一行，不会把日志弄乱


def test_hard_crash_is_kept_for_the_next_start(tmp_path):
    assert run(tmp_path, "import faulthandler; faulthandler._sigsegv()").returncode != 0
    assert "Current thread" in (tmp_path / "crash.log").read_text(encoding="utf-8", errors="replace")
    again = run(tmp_path, "print(steplog.last_crash)")
    assert "Current thread" in again.stdout and not (tmp_path / "crash.log").read_text(encoding="utf-8")
