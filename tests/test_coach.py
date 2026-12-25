"""跨回合失误跟踪、复盘和新手小课堂。"""

import copy

from civ_mcp import lua as lq

from civ6_advisor import coach, teach
from civ6_advisor.mock import mock_situation
from civ6_advisor.rules import analyze


def _turn(sit, n):
    s = copy.deepcopy(sit)
    s.overview.turn = n
    return s


def _builder(sit):
    return next(u for u in sit.units if "BUILDER" in u.unit_type.upper() and u.build_charges > 0)


def test_free_swap_detected_and_missed():
    t = coach.Tracker()
    base = mock_situation()
    s1 = _turn(base, 10)
    t.observe(s1)
    assert not s1.free_swap
    s2 = _turn(base, 11)
    s2.tech.completed_civic_count += 1
    t.observe(s2)
    assert s2.free_swap
    # 规则引擎知道这回合免费
    titles = [f.title for f in analyze(s2)]
    if any("建议换卡" in x for x in titles):
        assert any("本回合免费" in x for x in titles)
    # 下一回合卡组没变：如果当时有更好的卡，就算错过
    s3 = _turn(s2, 12)
    t.observe(s3)
    assert not s3.free_swap
    swaps = t.data["prev"]
    assert t.data["chances"]["free_swap"] == 1
    assert "missed_swap" in t.data["counts"] or swaps.get("swaps", 0) == 0


def test_same_turn_is_idempotent():
    t = coach.Tracker()
    s = _turn(mock_situation(), 20)
    a = t.observe(s)
    b = t.observe(copy.deepcopy(s))
    assert [f.title for f in a] == [f.title for f in b]
    assert t.data["turns_seen"] == 1


def test_idle_builder_reminder():
    t = coach.Tracker()
    base = mock_situation()
    if not any("BUILDER" in u.unit_type.upper() and u.build_charges > 0 for u in base.units):
        base.units.append(lq.UnitInfo(999, 999, "建造者", "UNIT_BUILDER", 5, 5, 2, 2, 100, 100, build_charges=3))
    out = []
    for n in range(30, 34):
        out = t.observe(_turn(base, n))
    hits = [f for f in out if "建造者在原地闲了" in f.title]
    assert hits and hits[0].plots
    assert t.data["counts"]["idle_builder"] >= 1
    # 动了就清零
    moved = _turn(base, 34)
    _builder(moved).x += 1
    assert not [f for f in t.observe(moved) if "建造者在原地闲了" in f.title]


def test_gold_hoard_and_governor_streaks():
    t = coach.Tracker()
    base = mock_situation()
    base.overview.gold = 900
    base.governors.points_available = 1
    out = []
    for n in range(40, 46):
        out = t.observe(_turn(base, n))
    titles = [f.title for f in out]
    assert any("金币已经囤了" in x for x in titles)
    assert any("总督头衔已经放了" in x for x in titles)


def test_lost_city_and_review():
    t = coach.Tracker()
    base = mock_situation()
    t.observe(_turn(base, 50))
    s = _turn(base, 51)
    lost = s.cities.pop()
    t.observe(s)
    assert t.data["counts"]["lost_city"] == 1
    text = t.review(s)
    assert "丢了城市" in text and lost.name in text
    assert "下次：" in text


def test_new_game_resets(tmp_path):
    p = tmp_path / "games" / "current.json"
    t = coach.Tracker(p)
    t.observe(_turn(mock_situation(), 80))
    assert p.exists()
    t2 = coach.Tracker(p)  # 重新打开能接着记
    assert t2.data["last_turn"] == 80
    t2.observe(_turn(mock_situation(), 3))  # 回合倒退 = 新的一局
    assert t2.data["start_turn"] == 3
    assert len(list(p.parent.glob("*.json"))) == 2  # 旧的归档了


def test_review_empty():
    assert "还没有记录" in coach.Tracker().review()


def test_classroom_one_lesson_at_a_time(tmp_path):
    c = teach.Classroom(tmp_path / "taught.json")
    s = mock_situation()
    first = c.next(s, analyze(s))
    assert first is not None
    c.mark(first.id)
    second = c.next(s, analyze(s))
    assert second is None or second.id != first.id
    # 记住讲过的
    c2 = teach.Classroom(tmp_path / "taught.json")
    assert first.id in c2.seen
    c2.reset()
    assert not c2.seen


def test_free_swap_lesson_first():
    c = teach.Classroom()
    s = mock_situation()
    s.free_swap = True
    assert c.next(s, []).id == "free_swap"


def test_lessons_never_crash_on_sparse_situation():
    from civ6_advisor.game import Situation

    s = Situation(overview=mock_situation().overview)
    c = teach.Classroom()
    for _ in range(len(teach.LESSONS)):
        x = c.next(s, [])
        if x is None:
            break
        c.mark(x.id)


def test_reminders_stop_once_handled_in_the_same_turn():
    """头衔放了几回合没用、使者没派：玩家这回合处理掉以后，不用等下回合就不再提。"""
    import copy

    from civ6_advisor.mock import mock_situation

    t = coach.Tracker()
    sit = mock_situation()
    sit.envoys.tokens_available = 2
    sit.overview.gold = 5000
    for turn in range(60, 66):
        sit.overview.turn = turn
        said = t.observe(sit)
    assert any("使者" in f.title for f in said) and any("金币已经囤" in f.title for f in said)
    now = copy.deepcopy(sit)
    now.envoys.tokens_available = 0
    said = t.observe(now)
    assert not any("使者" in f.title for f in said) and any("金币已经囤" in f.title for f in said)
    now.overview.gold = 20
    assert not any("金币已经囤" in f.title for f in t.observe(now))
