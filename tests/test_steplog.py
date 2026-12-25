"""步骤日志：每次读取前后落盘；最后一步没完成能被识别；诊断报告包含日志。"""

import importlib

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
    body = sl.report({"AI 军师": "关"}).read_text(encoding="utf-8")
    assert "最后一步没有完成：对手情报" in body and "AI 军师：关" in body
    sl.note("军师启动")
    assert sl.last_unfinished() is None


def test_report_says_how_long_each_read_takes(sl):
    for cid in (65536, 131073):
        with sl.step(f"可造列表({cid})"), sl.timed(sl.label_of("x")):
            pass
    body = sl.report({}).read_text(encoding="utf-8")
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
