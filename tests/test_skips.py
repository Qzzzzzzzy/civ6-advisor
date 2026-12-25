"""读到一半断开过的那几项：先不读，能恢复，换新版本自动重试。"""

import json

from civ6_advisor import skips
from civ6_advisor.skips import Skips


def test_remembered_across_restarts(tmp_path):
    p = tmp_path / "skips.json"
    a = Skips(p)
    a.add("外交")
    assert "外交" in Skips(p) and "对手情报" not in Skips(p)
    a.clear()
    assert Skips(p).labels() == []


def test_essential_reads_are_never_skipped(tmp_path):
    a = Skips(tmp_path / "skips.json")
    a.add("城市")
    a.add("回合")
    assert "城市" not in a and a.labels() == []


def test_frequent_little_read_needs_two_strikes():
    """每几秒读一次的，玩家正常退出游戏时也可能碰巧撞上。"""
    a = Skips()
    a.add("你的操作")
    assert "你的操作" not in a
    a.add("你的操作")
    assert "你的操作" in a


def test_new_version_tries_again(tmp_path):
    p = tmp_path / "skips.json"
    p.write_text(json.dumps({"version": "0.0.1", "lost": {"外交": 3}}), encoding="utf-8")
    assert Skips(p).labels() == []
    p.write_text("坏的", encoding="utf-8")
    assert Skips(p).labels() == []


def test_unwritable_folder_is_fine(tmp_path):
    f = tmp_path / "x"
    f.write_text("")
    Skips(f / "skips.json").add("外交")


def test_labels_match_the_names_reads_are_logged_under():
    from civ6_advisor.game import READ_ONLY_METHODS

    names = set(READ_ONLY_METHODS.values()) | {"回合"}
    assert skips.ESSENTIAL | skips.TWICE <= names
