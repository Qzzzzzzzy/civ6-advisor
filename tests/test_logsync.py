"""运行记录自动存到 GitHub：该传的传到，传不上去不丢，不该传的不传。"""

import time

import pytest
from fakegithub import FakeGitHub

from civ6_advisor import logsync, runlog

GOOD = "github_pat_good"


@pytest.fixture
def hub(monkeypatch):
    h = FakeGitHub()
    monkeypatch.setattr(logsync, "API", h.url)
    monkeypatch.setattr(logsync, "RETRY", (.05, .05))
    yield h
    h.close()


@pytest.fixture
def sync(hub, tmp_path):
    made = []

    def go(token=GOOD):
        s = logsync.LogSync(token, tmp_path).start()
        made.append(s)
        return s

    yield go
    for s in made:
        s.finish(2)


def until(ok, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if ok():
            return True
        time.sleep(.01)
    return False


def run(folder, name="2026-12-25/111500", text="第一回合"):
    p = folder / f"{name}.txt"
    runlog.write(p, f"文明6军师 运行记录\n概要：罗马 {text}\n正文")
    return p


def test_uploads_new_and_changed_records_only(hub, sync, tmp_path):
    p = run(tmp_path)
    s = sync()
    assert until(lambda: "2026-12-25/111500.txt" in hub.files)
    assert hub.files["2026-12-25/111500.txt"] == p.read_text(encoding="utf-8") and "README.md" in hub.files
    assert hub.commits[-1] == ("2026-12-25/111500.txt", "罗马 第一回合")  # 提交说明就是概要，在网页上一眼看得出是哪次
    assert until(lambda: "已存到 GitHub" in s.status) and s.repo == "me/civ6-advisor-logs"
    run(tmp_path, text="第二回合")
    s.push(now=True)
    assert until(lambda: hub.commits[-1][1] == "罗马 第二回合")
    n = len(hub.requests)
    s.push(now=True)
    time.sleep(.2)
    assert len(hub.requests) == n  # 没变就一个请求都不发


def test_reopening_does_not_upload_everything_again(hub, sync, tmp_path):
    run(tmp_path)
    s = sync()
    assert until(lambda: len(hub.commits) == 2)
    s.finish(2)
    run(tmp_path, "2026-12-26/080000", "下一次")
    s2 = sync()
    assert until(lambda: len(hub.commits) == 3) and hub.commits[-1][0] == "2026-12-26/080000.txt"
    s2.finish(2)
    (tmp_path / "uploaded.json").unlink()  # 忘了传过哪些：问一下 GitHub 上的版本再覆盖
    run(tmp_path, text="改过")
    sync()
    assert until(lambda: "改过" in hub.files["2026-12-25/111500.txt"])


def test_someone_edited_the_file_on_github(hub, sync, tmp_path):
    run(tmp_path)
    s = sync()
    assert until(lambda: len(hub.commits) == 2)
    hub.files["2026-12-25/111500.txt"] = "在网页上改过"
    run(tmp_path, text="第二回合")
    s.push(now=True)
    assert until(lambda: "第二回合" in hub.files["2026-12-25/111500.txt"])


@pytest.mark.parametrize("trouble", ["fail", "limited"])
def test_keeps_trying_when_github_is_unreachable(hub, sync, tmp_path, trouble):
    setattr(hub, trouble, 3)
    run(tmp_path)
    s = sync()
    assert until(lambda: "晚点再传" in s.status) and s.ok
    assert until(lambda: "2026-12-25/111500.txt" in hub.files)


def test_no_network_at_all(monkeypatch, sync, tmp_path):
    monkeypatch.setattr(logsync, "API", "http://127.0.0.1:9")
    run(tmp_path)
    s = sync()
    assert until(lambda: "连不上 GitHub" in s.status) and s.ok
    assert (tmp_path / "2026-12-25/111500.txt").exists()


@pytest.mark.parametrize("setup, token, say", [
    (dict(private=False), GOOD, "公开的"),
    (dict(exists=False), GOOD, "先建好这个仓库"),
    ({}, "github_pat_wrong", "过期"),
    ({}, "github_pat_readonly", "Read and write"),
])
def test_refuses_and_says_what_to_do(hub, sync, tmp_path, setup, token, say):
    for k, v in setup.items():
        setattr(hub, k, v)
    run(tmp_path)
    s = sync(token)
    assert until(lambda: not s.ok) and say in s.status
    assert hub.commits == [] and hub.files == {}
    n = len(hub.requests)
    s.push(now=True)
    time.sleep(.15)
    assert len(hub.requests) == n  # 不会反复去敲门


def test_last_record_is_uploaded_before_leaving(hub, sync, tmp_path):
    s = sync()
    assert until(lambda: s.repo)
    run(tmp_path, text="正常退出")
    s.push(now=True)
    s.finish(5)
    assert "正常退出" in hub.files["2026-12-25/111500.txt"]


def test_leaving_never_takes_long(hub, sync, tmp_path):
    hub.hang = 3
    run(tmp_path)
    s = sync()
    t0 = time.time()
    s.finish(.3)
    assert time.time() - t0 < 1


def test_uploads_every_few_turns_not_every_turn(hub, sync, tmp_path):
    s = sync()
    assert until(lambda: s.repo)
    for i in range(25):
        run(tmp_path, text=f"第 {i} 回合")
        s.push()
        time.sleep(.02)
    time.sleep(.2)
    assert 2 <= sum(1 for f, _ in hub.commits if f.startswith("2026")) <= 3


def test_links_are_filled_in():
    assert "name=civ6-advisor-logs" in logsync.NEW_REPO and "visibility=private" in logsync.NEW_REPO
    assert "contents=write" in logsync.NEW_TOKEN and "expires_in=366" in logsync.NEW_TOKEN
    assert logsync.TOKEN.fullmatch("github_pat_" + "11ABCDEFG0123456789_abcdefghij")
    assert not logsync.TOKEN.fullmatch("随便什么文字")


def test_strange_proxy_settings_do_not_crash_the_app(monkeypatch, sync, tmp_path):
    monkeypatch.setenv("ALL_PROXY", "weird://127.0.0.1:1")
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    s = sync()  # 界面线程里调用：这里不能抛错
    assert until(lambda: "上传出错" in s.status or "连不上" in s.status)
