"""「路线」「百科」两页，和它们跟别的页面之间的跳转（离屏运行）。"""

import pytest
from stages import game_at
from test_overlay import app, click, feed, rows, settle, texts, win  # noqa: F401

from civ6_advisor import guide, route, theme
from civ6_advisor import overlay as ov
from civ6_advisor.rules import analyze
from civ6_advisor.smoke import cut_texts
from civ6_advisor.widgets import GoalRow, HexRoad, LinkRow, PaceRow


def go(w, sit):
    w.on_update(sit, analyze(sit))
    settle()
    return sit


def links(widget):
    from civ6_advisor.widgets import ElideLabel

    return [r.findChildren(ElideLabel)[0].text() for r in widget.findChildren(LinkRow) if not r.isHidden()]


def open_link(widget, title):
    from civ6_advisor.widgets import ElideLabel

    next(r for r in widget.findChildren(LinkRow) if not r.isHidden() and r.findChildren(ElideLabel)[0].text() == title).clicked.emit()
    settle()


# ---------------- 路线


def test_road_shows_where_you_are_and_what_is_next(win):  # noqa: F811
    s = go(win, game_at(100))
    win.set_tab(ov.ROAD)
    t = texts(win.road)
    v = route.view(s)
    assert "科技胜利" in t and "第 3 步，共 5 步" in t and "大约第 340 回合赢" in t and v.next.goal.how in t
    assert len(win.road.findChildren(PaceRow)) == 3 and "跟得上" in t
    assert win.goal.isVisible() or win.pages.currentIndex() != ov.TURN
    assert win.goal_step.text() == "科技路线，第 3 步" and v.next.text in win.goal_text.text()


def test_clicking_a_step_previews_it(win):  # noqa: F811
    go(win, game_at(100))
    win.road.findChildren(HexRoad)[-1].picked.emit(4)
    settle()
    t = texts(win.road)
    assert "第 5 步，还没到" in t and "上太空" in t and "先不用管" not in t
    click(win.road, "回到现在")
    assert "第 3 步，共 5 步" in texts(win.road)


def test_goal_opens_and_closes(win):  # noqa: F811
    go(win, game_at(100))

    def shown():
        return [r for r in win.road.findChildren(GoalRow) if not r.isHidden()]

    assert [r.property("open") for r in shown()].count(True) == 1  # 默认展开最该做的那个
    r = next(r for r in shown() if not r.property("open"))
    gid = r.state.goal.id
    r.clicked.emit()
    settle()
    assert [r.state.goal.id for r in shown() if r.property("open")] == [gid]
    next(r for r in shown() if r.property("open")).clicked.emit()
    settle()
    assert not any(r.property("open") for r in shown())


def test_picking_another_route_reaches_the_worker(win):  # noqa: F811
    go(win, game_at(60))
    picked = []
    win.request_route.connect(picked.append)
    click(win.road, "换一条")
    t = texts(win.road)
    assert all(f"{k}胜利" in t for k in route.KINDS) and "推荐" in t and "正在走" in t
    click(win.road, "走这条")  # 除了正在走的，第一个能走的
    assert picked and picked[0] in route.KINDS and picked[0] != "科技"
    assert "给建议" in win.status.text() and not win.road.choosing


def test_worker_applies_the_route(monkeypatch):
    w = ov.GameWorker.__new__(ov.GameWorker)
    ov.QObject.__init__(w)
    got = []
    w.tracker, w._last_sit, w.playstyle, w.auto_mark = ov.coach.Tracker(), game_at(60), None, False
    w.updated.connect(lambda s, f: got.append((s, f)))
    w.set_route("征服")
    s, f = got[-1]
    assert s.route == "征服" and not s.route_auto and any("下一个目标" in x.title for x in f)
    w.set_route(None)
    assert got[-1][0].route_auto


def test_blocked_routes_cannot_be_picked(win):  # noqa: F811
    s = game_at(140)
    go(win, s)
    click(win.road, "换一条")
    t = texts(win.road)
    assert "来不及" in t
    from PySide6.QtWidgets import QPushButton

    assert sum(1 for b in win.road.findChildren(QPushButton) if b.text() == "走这条" and not b.isHidden()) == 3


def test_slow_game_says_what_to_fix(win):  # noqa: F811
    go(win, game_at(150, mult=0.6))
    t = texts(win.road)
    assert "慢" in t and "自然哲学" in t


def test_playstyle_button_moved_here(win):  # noqa: F811
    s = feed(win)
    sent = []
    win.request_playstyle.connect(sent.append)
    click(win.road, "按这个流派给我建议")
    assert sent == [ov.playstyle_for(s.civ.civ_type).id]


def test_quiet_turn_shows_the_goal_in_mini_mode(win):  # noqa: F811
    s = game_at(100)
    win.on_update(s, [])
    win.set_mini(True)
    settle()
    assert win.mini_text.text().startswith("没有非做不可的事。路线：")


# ---------------- 百科


def test_guide_search_open_and_back(win):  # noqa: F811
    win.set_tab(ov.GUIDE)
    win.guide.query.setText("住房不够")
    win.guide._search()
    settle()
    assert links(win.guide)[0] == "住房不够怎么办"
    open_link(win.guide, "住房不够怎么办")
    t = texts(win.guide)
    assert "粮仓" in t and "‹ 返回" in [b.text() for b in win.guide.findChildren(ov.QWidget) if hasattr(b, "text") and callable(b.text)]
    click(win.guide, "‹ 返回")
    assert "住房不够怎么办" in links(win.guide) and win.guide.query.text() == "住房不够"
    click(win.guide, "清空")
    assert "这个游戏在玩什么" in links(win.guide) and win.guide.query.text() == ""


def test_nothing_found_offers_a_way_out(win):  # noqa: F811
    win.guide.query.setText("薛定谔")
    win.guide._search()
    settle()
    assert "没找到" in texts(win.guide) and links(win.guide)


def test_every_article_opens(win):  # noqa: F811
    feed(win)
    win.set_tab(ov.GUIDE)
    for name, items in guide.shelves():
        win.guide.home()
        settle()
        if name != guide.START:  # 「第一次玩」直接列在首页
            open_link(win.guide, name)
        for a in items[:3]:
            assert a.title in links(win.guide)
            win.guide.open(a)
            settle()
            assert a.title in texts(win.guide)
            win.guide.back()
            settle()


def test_reading_does_not_get_interrupted_by_a_new_turn(win):  # noqa: F811
    s = feed(win)
    win.set_tab(ov.GUIDE)
    a = guide.find("五种赢法，第一局选哪条")
    win.guide.open(a)
    s.overview.turn += 1
    feed(win, s)
    assert a.title in texts(win.guide)


def test_what_is_this_jumps_and_comes_back(win):  # noqa: F811
    feed(win)
    f = rows(win)[0].finding
    click(rows(win)[0], "这是什么")
    assert win.pages.currentIndex() == ov.GUIDE and guide.about(f).title in texts(win.guide)
    click(win.guide, "‹ 返回")
    assert win.pages.currentIndex() == ov.TURN


def test_lesson_links_to_the_long_version(win):  # noqa: F811
    feed(win)
    assert win.lesson and win.lesson.more
    click(win.scroll, "详细看")
    assert win.lesson.more in texts(win.guide)


def test_reading_before_the_game_is_connected(win):  # noqa: F811
    win.on_conn("未连接文明6（需进入对局并开启 Tuner）")
    settle()
    assert links(win.scroll) == list(ov.FIRST_READ)
    open_link(win.scroll, "第一局这样开")
    assert "盘古大陆" in texts(win.guide)
    assert "连上游戏后" in texts(win.road)


def test_game_text_can_be_imported_only_when_connected(win, monkeypatch):  # noqa: F811
    monkeypatch.setattr(guide.get_kb(), "has_game_data", False)
    win.guide.home()
    assert "连上游戏后，还能把" in texts(win.guide)
    feed(win)
    asked = []
    win.request_want_kb.connect(asked.append)
    click(win.guide, "读一份")
    assert asked == [True]


def test_typing_box_is_the_one_clicked(win):  # noqa: F811
    win._enable_typing(True, box=win.guide.query)
    assert win._typing_box is win.guide.query
    win._enable_typing(False)
    win._enable_typing(True, box=win.ask_box)
    assert win._typing_box is win.ask_box
    win._enable_typing(False)


# ---------------- 放不放得下


@pytest.mark.parametrize("scale", ["标准", "特大"])
def test_nothing_is_cut_at_the_narrowest(win, scale):  # noqa: F811
    win.resize(300, 700)
    win.set_font(scale)
    for kind, turn, kw in (("科技", 12, {}), ("科技", 170, {"mult": 0.6}), ("科技", 330, {"launched": 4, "flown": 12}), ("文化", 240, {}), ("外交", 240, {}),
                           ("征服", 120, {}), ("宗教", 150, {})):
        go(win, game_at(turn, kind, **kw))
        for i in (ov.TURN, ov.ROAD):
            win.set_tab(i)
            settle()
            assert cut_texts(win) == [], (kind, turn, i)
        win.road._choose()
        settle()
        assert cut_texts(win) == [], (kind, turn, "换路线")
        win.road._choose()
    win.set_tab(ov.GUIDE)
    for a in guide.articles()[::7]:
        win.guide.open(a)
        settle()
        assert cut_texts(win) == [], a.title
    theme.set_scale("标准")
