"""攻略转成的规则：忠诚度算账、城邦宗主、攻城、创教、外交支持、难度。"""

from civ_mcp import lua as lq

from civ6_advisor.kb import KnowledgeBase
from civ6_advisor.mock import mock_situation
from civ6_advisor.rules import analyze


def _find(sit, word):
    return [f for f in analyze(sit) if word in f.title]


def test_loyalty_fix_adds_up():
    s = mock_situation()
    c = s.cities[0]
    c.loyalty_per_turn, c.amenities, c.food_surplus = -7.0, 1, 2
    s.governors.appointed = []
    a = _find(s, f"{c.name} 忠诚度在下降")[0].action
    assert "总督" in a and "够补上" in a
    c.loyalty_per_turn = -20.0
    assert "还不够" in _find(s, f"{c.name} 忠诚度在下降")[0].action


def test_star_city_state_wins():
    s = mock_situation()
    s.envoys.city_states = [lq.CityStateInfo(1, "里斯本", "Trade", 0, -1, "None", True),
                            lq.CityStateInfo(2, "桑给巴尔", "Trade", 0, -1, "None", True)]
    f = _find(s, "使者：派")[0]
    assert "桑给巴尔" in f.title and "奢侈品" in f.detail


def test_attack_plan_mentions_walls():
    s = mock_situation()
    s.facts.military = 500
    s.diplomacy[0].is_at_war, s.diplomacy[0].military_strength = True, 100
    f = [x for x in analyze(s) if x.title.startswith("正在与") and "占优" not in x.title]
    assert f and "城墙" in f[0].action


def test_prophet_founds_religion():
    s = mock_situation()
    s.overview.our_religion = None
    assert not _find(s, "大预言家到了")
    s.units[0].unit_type = "UNIT_GREAT_PROPHET"
    assert "职业道德" in _find(s, "大预言家到了")[0].action


def test_favor_and_difficulty():
    s = mock_situation()
    s.overview.diplomatic_favor = 150
    for r in s.rivals:
        r.diplo_vp = 2
    assert _find(s, "外交支持，可以卖")
    if s.rivals:
        s.rivals[0].diplo_vp = 16
        next(r for r in s.extras.victory if r.name == s.rivals[0].name).diplomatic = 16
        assert _find(s, "外交胜利已经走到 80%") and not _find(s, "外交支持，可以卖")
        s.extras.victory = []  # 没读到排名数据，用 civ6-mcp 的
        assert _find(s, "外交胜利点数接近 20")
    s.overview.turn = 3
    assert _find(s, "难度：前期先求稳")


def test_new_topics_loaded_and_tagged():
    kb = KnowledgeBase()
    names = {e.name for e in kb.entries if e.kind == "GUIDE"}
    for n in ("攻城：先看有没有城墙", "忠诚度怎么算", "创教后信条怎么选", "科技胜利路线图（新手版）", "难度差在哪", "区域打六折"):
        assert n in names
    assert any("攻城" in e.name or "进攻" in e.name for e in kb.guides_for({"战争", "征服胜利"}, k=4))
