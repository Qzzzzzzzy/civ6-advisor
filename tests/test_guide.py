"""百科：内容完整、搜得到、从建议能跳过去。"""

import re

import pytest
from stages import game_at

from civ6_advisor import guide, teach
from civ6_advisor.kb import get_kb
from civ6_advisor.rules import Finding, Priority, analyze
from civ6_advisor.rules.base import RULES

ARTICLES = guide.articles()


def test_titles_are_unique_and_links_resolve():
    titles = [a.title for a in ARTICLES]
    assert len(titles) == len(set(titles))
    for a in ARTICLES:
        for t in a.more:
            assert guide.find(t), (a.title, t)
    for x in teach.LESSONS:
        assert guide.find(x.more), (x.id, x.more)
    for _, t in guide.ABOUT:
        assert guide.find(t), t


def test_every_answer_is_readable():
    for a in ARTICLES:
        assert 30 <= len(a.text) <= 1100, (a.title, len(a.text))
        assert "锤" not in a.text and "产能" not in a.text, a.title  # 新手看不懂的说法
        assert a.text.count("**") % 2 == 0, a.title
        assert not re.search(r"标签：|接着看：", a.text), a.title
        assert a.shelf == guide.LESSONS_SHELF or a.tags, a.title
        for kind, body in guide.blocks(a.text):
            assert body and kind in ("h", "p", "li", "n"), a.title


def test_readme_counts_are_true():
    from pathlib import Path

    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    faq = sum(1 for a in ARTICLES if a.shelf not in (guide.START, guide.LESSONS_SHELF))
    start = sum(1 for a in ARTICLES if a.shelf == guide.START)
    assert f"{start} 篇入门文章、{faq} 条常见问题、{len(teach.LESSONS)} 节小课" in text and f"共 {len(teach.LESSONS)} 课" in text


def test_shelves_cover_everything():
    shelves = guide.shelves()
    names = [n for n, _ in shelves]
    assert names[0] == guide.START and names[-2:] == [guide.LESSONS_SHELF, guide.DEEP]
    assert sum(len(v) for _, v in shelves) == len(ARTICLES) + len(guide.deep())
    assert len(names) >= 12 and all(v for _, v in shelves)


@pytest.mark.parametrize("q, title", [
    ("住房不够", "住房不够怎么办"), ("住房满了怎么办", "住房不够怎么办"), ("人口不长", "城市不长人口了怎么办"), ("怎么赢", "五种赢法，第一局选哪条"),
    ("国家公园", "国家公园怎么建"), ("蛮族", "蛮族老来骚扰怎么办"), ("没钱", "每回合金币是负的怎么办"), ("金币负数", "每回合金币是负的怎么办"),
    ("忠诚度", "忠诚度在掉怎么办"), ("怎么结盟", "怎么交朋友和结盟"), ("不知道干什么", "打到中期，不知道做什么了"), ("飞船太慢", "飞船飞得太慢怎么办"),
    ("区域放不下", "为什么这里放不了区域"), ("城墙打不动", "打城墙几乎不掉血"), ("世界议会", "世界议会怎么投"), ("什么时候能赢", "怎么看自己能不能赢"),
    ("升级单位", "兵怎么升级"), ("别人快赢了", "别人快赢了怎么拦"), ("第一局选什么文明", "第一局这样开"), ("旅游", "旅游和游客怎么算"),
    ("通电", "电是什么，怎么通电"), ("换政策卡", "政策卡怎么选"), ("成就", "开着它会影响成就吗"), ("被宣战", "突然有人向我宣战"),
])
def test_newcomer_questions_find_the_answer(q, title):
    got = [a.title for a in guide.search(q)]
    assert title in got[:2], (q, got[:4])


def test_search_is_quiet_on_nonsense():
    assert guide.search("") == [] and guide.search("   ") == []
    assert len(guide.search("量子纠缠薛定谔")) <= 2


def test_blocks():
    b = guide.blocks("开头\n接着一行\n\n## 小标题\n- 甲\n- 乙\n  续\n\n1. **一**\n2. 二")
    assert b == [("p", "开头接着一行"), ("h", "小标题"), ("li", "甲"), ("li", "乙续"), ("n", "1|**一**"), ("n", "2|二")]
    assert guide.plain("**甲**\n- 乙") == "甲 乙"


def test_most_advice_links_to_an_article():
    """悬浮窗里点「这是什么」：常见的建议大多有得看。"""
    seen, linked = set(), set()
    for kind in ("科技", "文化", "外交", "征服", "宗教"):
        for turn in (10, 45, 100, 170, 260, 330):
            for f in analyze(game_at(turn, kind, mult=0.7 if turn % 20 else 1.0)):
                t = re.sub(r"\d+", "#", f.title)
                seen.add(t)
                if guide.about(f):
                    linked.add(t)
    assert len(linked) / len(seen) >= 0.7, sorted(seen - linked)[:20]


def test_advice_goes_to_the_right_article():
    def to(title, action=""):
        a = guide.about(Finding(Priority.HIGH, "", title, "", action))
        return a.title if a else None

    assert to("长安 忠诚度在下降", "派一个总督过来") == "忠诚度在掉怎么办"  # 先看标题，再看做法
    assert to("北京 住房已满") == "住房不够怎么办"
    assert to("世界议会还有 2 回合开") == "世界议会怎么投"
    assert to("飞船在路上：亚琛造激光站") == "飞船飞得太慢怎么办"
    assert to("没听过的事") is None


def test_ai_can_look_up_the_same_answers():
    kb = get_kb()
    assert any(e.kind == "FAQ" and "国家公园" in e.name for e in kb.search("国家公园怎么建"))


def test_rules_have_no_shoptalk():
    """建议里不说「锤」「产能」这种老玩家的话。"""
    assert RULES
    for turn in (10, 60, 120, 200, 300):
        for f in analyze(game_at(turn, mult=0.7)):
            assert "锤子" not in f.title + f.detail + f.action, f.title
