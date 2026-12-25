"""游戏配置改写测试。"""

import json
import os
from pathlib import Path

import pytest

from civ6_advisor import gameconfig as gc

SAMPLE = (
    ";; Civilization VI app options\r\n"
    "; Run in fullscreen mode\r\n"
    "FullScreen 1\r\n"
    "; Borderless window\r\n"
    "WindowedBorderless 0\r\n"
    "RenderWidth 2560\r\n"
    "RenderHeight 1440\r\n"
    "EnableTuner 0\r\n"
    ";EnableTuner 1\r\n"
)


def test_read_options_skips_comments():
    o = gc.read_options(SAMPLE)
    assert o["FullScreen"] == "1" and o["EnableTuner"] == "0" and o["RenderWidth"] == "2560"
    assert gc.describe_mode(o) == "独占全屏"


def test_patch_to_borderless_and_tuner():
    r = gc.patch_options(SAMPLE)
    o = gc.read_options(r.text)
    assert o["FullScreen"] == "0" and o["WindowedBorderless"] == "1" and o["EnableTuner"] == "1"
    assert r.borderless_key == "WindowedBorderless"
    assert gc.describe_mode(o) == "无边框全屏"
    assert ";EnableTuner 1\r\n" in r.text  # 注释原样保留
    assert r.text.count("\r\n") == SAMPLE.count("\r\n")  # 行尾风格不变
    assert not r.warnings


def test_patch_is_idempotent():
    once = gc.patch_options(SAMPLE).text
    again = gc.patch_options(once)
    assert not again.changed and again.text == once


def test_missing_keys_append_tuner_and_warn():
    r = gc.patch_options("FullScreen 1\nRenderWidth 1920")
    o = gc.read_options(r.text)
    assert o["EnableTuner"] == "1" and o["FullScreen"] == "0"
    assert r.warnings and "无边框" in r.warnings[0]
    assert r.text.endswith("EnableTuner 1\n")


def test_tuner_only_keeps_fullscreen():
    r = gc.patch_options(SAMPLE, borderless=False)
    assert gc.read_options(r.text)["FullScreen"] == "1"


def test_apply_and_restore(tmp_path: Path):
    p = tmp_path / "AppOptions.txt"
    p.write_bytes(SAMPLE.encode())
    r = gc.apply(p)
    assert r.changed and gc.has_backup(p)
    gc.apply(p)  # 第二次不覆盖最原始的备份
    assert gc.read_options(p.read_text())["EnableTuner"] == "1"
    assert gc.restore(p)
    assert p.read_bytes() == SAMPLE.encode() and not gc.has_backup(p)
    assert not gc.restore(p)


FOLDER = "Sid Meier's Civilization VI"


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """一台假的 Windows 电脑：设置、Epic 的记录都在临时文件夹里。"""
    monkeypatch.setattr(gc, "IS_WIN", True)
    monkeypatch.setattr(gc.Path, "home", classmethod(lambda cls: Path(tmp_path / "me")))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    monkeypatch.delenv("OneDrive", raising=False)
    monkeypatch.setattr(gc, "_steam_url", lambda: None)
    opened = []
    monkeypatch.setattr(gc.os, "startfile", opened.append, raising=False)

    def settings(name, when, root="local/Firaxis Games", log=None):
        d = tmp_path / root / name
        (d / "Logs").mkdir(parents=True, exist_ok=True)
        f = d / "AppOptions.txt"
        f.write_bytes(SAMPLE.encode())
        os.utime(f, (when, when))
        if log:
            (d / "Logs/Lua.log").write_text("x")
            os.utime(d / "Logs/Lua.log", (log, log))
        return f

    settings.opened, settings.root = opened, tmp_path
    return settings


def test_finds_the_epic_settings_folder(pc):
    pc("Sid Meier's Civilization VII", 9000)  # 文明7，不能认错
    assert gc.find_appoptions() is None
    f = pc(FOLDER + " (Epic)", 1000)
    assert gc.find_appoptions() == f


def test_one_file_per_edition_last_played_first(pc):
    pc(FOLDER, 1000, "me/Documents/My Games")  # 老版本留下的位置
    a, b = pc(FOLDER, 2000), pc(FOLDER + " (Epic)", 1500, log=3000)  # 设置没动过，但最近玩的是它
    assert gc.find_all_appoptions() == [b, a]
    for f in (a, b):
        assert gc.apply(f).changed
    assert gc.find_all_appoptions() == [b, a]  # 改设置不影响「最近玩的是哪个」


def epic_old(root, app="Kinglet", **kw):
    d = root / "programdata/Epic/EpicGamesLauncher/Data/Manifests"
    d.mkdir(parents=True, exist_ok=True)
    row = {"FormatVersion": 0, "AppName": app, "CatalogNamespace": "ns1", "CatalogItemId": "item1", "MainGameAppName": "Kinglet"} | kw
    (d / f"{app}.item").write_text(json.dumps(row), encoding="utf-8")


def epic_new(root, *rows):
    d = root / "local/com.epicgames.eglv2"
    d.mkdir(parents=True, exist_ok=True)
    head = {"version": 1, "writtenAt": "2026-12-03T16:56:12Z", "entries": len(rows)}
    (d / "installations.jsonl").write_text("\n".join(json.dumps(r) for r in (head, *rows)) + "\n{坏掉的一行", encoding="utf-8")


def row(iid, app, **kw):
    return {"installationId": iid, "complete": True, "namespace": "ns2", "itemId": "item2", "artifactId": app} | kw


def test_starts_the_epic_version(pc):
    assert not gc.launch_game() and pc.opened == []  # 没找到装在哪：不乱开
    epic_old(pc.root, "KingletAztec")  # 只有 DLC 的记录
    assert not gc.launch_game()
    epic_old(pc.root)
    assert gc.launch_game()
    assert pc.opened == ["com.epicgames.launcher://apps/ns1%3Aitem1%3AKinglet?action=launch&silent=true"]


def test_reads_the_new_epic_launcher_too(pc):
    epic_new(pc.root, row("a", "Kinglet", complete=False), row("b", "KingletAztec", parentInstallationId="a"), row("a", "Kinglet"))
    assert gc.installed() == {"Epic": "com.epicgames.launcher://apps/ns2%3Aitem2%3AKinglet?action=launch&silent=true"}
    epic_new(pc.root, row("a", "Kinglet"), row("a", "Kinglet", deleted=True))  # 后来卸载了
    assert gc.installed() == {}


def test_both_editions_opens_the_one_played_last(pc, monkeypatch):
    epic_old(pc.root)
    monkeypatch.setattr(gc, "_steam_url", lambda: "steam://rungameid/289070")
    pc(FOLDER, 2000), pc(FOLDER + " (Epic)", 1000)
    gc.launch_game()
    pc(FOLDER + " (Epic)", 1000, log=5000)
    gc.launch_game()
    assert [u.split(":")[0] for u in pc.opened] == ["steam", "com.epicgames.launcher"]


def test_looking_for_games_on_a_real_computer_never_fails():
    assert all(url.startswith(("com.epicgames.launcher://", "steam://")) for url in gc.installed().values())
