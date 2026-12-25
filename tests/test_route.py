"""胜利路线：科技树怎么走、跟不跟得上、第几步、预计第几回合赢、收官提醒。"""

import json

import pytest
from stages import game_at

from civ6_advisor import catchup, coach, names, pace, race, route, tree, victory
from civ6_advisor.extras import gp_star, gp_tip
from civ6_advisor.mock import demo_tracker, mock_situation
from civ6_advisor.report import full_brief
from civ6_advisor.rules import analyze, order
from civ6_advisor.tree import FALLBACK


def find(sit, *words):
    return next((f for f in analyze(sit) if all(w in f.title for w in words)), None)


def goal(sit, gid, kind=None):
    v = route.view(sit, kind)
    return next(s for s in v.goals + v.owed if s.goal.id == gid)


# ---------------- 科技树


def test_path_goes_through_every_prerequisite():
    p = FALLBACK.path("TECH_EDUCATION", {"TECH_WRITING"})
    assert p.steps[-1] == "TECH_EDUCATION" and "TECH_CURRENCY" in p.steps and "TECH_WRITING" not in p.steps
    have = {"TECH_WRITING"}
    for t in p.steps:  # 每一项轮到它时，前置都已经研究了
        assert all(n in have for n in FALLBACK.nodes[t].needs), t
        have.add(t)
    assert p.left == pytest.approx(sum(FALLBACK.nodes[t].left for t in p.steps))


def test_unknown_target_and_finished_target():
    assert FALLBACK.path("TECH_NOT_IN_THIS_VERSION", set()) is None
    assert FALLBACK.path("TECH_POTTERY", {"TECH_POTTERY"}).steps == []


def test_future_techs_are_only_an_estimate():
    """未来时代的前置每局随机，游戏不给看：离得远就不报数字。"""
    early, late = game_at(100), game_at(330)
    assert route.distance(early, "TECH_SMART_MATERIALS").turns is None
    assert "先把前面的研究完" in route.distance_text(early, "TECH_SMART_MATERIALS")
    assert "只能估" in route.distance_text(late, "TECH_SMART_MATERIALS")


def test_fallback_tree_is_whole():
    for t, n in FALLBACK.nodes.items():
        assert all(p in FALLBACK.nodes for p in n.needs), t
        assert t in names.TECH_CIVIC_CN, t
    for r in route.ROUTES.values():
        for t, use in r.keys:
            assert t in FALLBACK.nodes and use, t
        for st in r.stages:
            for g in st.goals:
                for t in (g.node, g.first):
                    assert not t or t in FALLBACK.nodes, (r.kind, g.id, t)


def test_unread_tree_shows_no_turns():
    s = game_at(100)
    s.tree = None
    k = route.distance(s, "TECH_EDUCATION")
    assert k.steps >= 1 and k.turns is None and "回合" not in route.distance_text(s, "TECH_EDUCATION")


# ---------------- 快慢和预计


def test_lines_only_go_up():
    for key in pace.LINES:
        v = [pace.line(key, t) for t in range(1, 420)]
        assert v == sorted(v)


@pytest.mark.parametrize("turn", [80, 130, 180, 230, 280])
def test_forecast_is_steady_when_the_pace_is(turn):
    """一直照参考线走，不管哪一回合看，预计都该差不多：第 340 回合左右。"""
    e = pace.eta(game_at(turn), "科技")
    assert 325 <= e.turn <= 360


def test_forecast_moves_with_the_pace():
    slow, ok, fast = (pace.eta(game_at(150, mult=m), "科技").turn for m in (0.6, 1.0, 1.6))
    assert fast + 15 < ok < slow - 30


def test_too_slow_says_so():
    s = game_at(150, mult=0.25)
    text = route.eta_text(s, route.view(s))
    assert "还赢不了" in text or "赢不了" in text


def test_quick_speed_scales():
    s = game_at(100, speed=67)
    assert pace.std_turn(s) == pytest.approx(149, abs=1)
    assert s.race.last_turn == 335 and 215 <= pace.eta(s, "科技").turn <= 245
    assert not any(g.slow for g in pace.gauges(s))


def test_forecast_keeps_quiet_early_and_without_data():
    s = game_at(30)
    assert route.eta_text(s, route.view(s)) == ""
    s = game_at(150)
    s.race = None
    assert pace.eta(s, "科技") is None and route.eta_text(s, route.view(s)) == ""


def test_culture_forecast_needs_a_trend():
    s = game_at(200, "文化")
    assert pace.eta(s, "文化").turn is None or pace.eta(s, "文化").turn > 200
    s.history = s.history[-3:]
    assert pace.eta(s, "文化") is None


def test_flight_counts_lasers():
    s = game_at(330, launched=4, flown=20)
    assert 335 <= pace.eta(s, "科技").turn <= 365


# ---------------- 第几步、差什么


@pytest.mark.parametrize("kind", route.KINDS)
def test_every_stage_of_every_route_can_be_shown(kind):
    last = -1
    for turn in (1, 20, 45, 90, 150, 240, 330):
        s = game_at(turn, kind)
        v = route.view(s)
        assert v.route.kind == kind and v.index >= last, turn  # 只会往前走
        last = v.index
        for g in v.goals + v.owed:
            assert "{" not in g.line and g.goal.how
        assert len({g.goal.id for g in v.goals + v.owed}) == len(v.goals + v.owed)  # 同一个目标不列两遍
    assert last == 4


def test_next_goal_is_something_you_can_do_now():
    s = game_at(170, mult=0.6)
    v = route.view(s)
    waiting = [g for g in v.goals if g.waiting]
    assert waiting and all("先要研究" in g.extra or "正在造" in g.extra for g in waiting)
    assert v.next is not None and not v.next.waiting and not v.next.far  # 化学还要几十回合：等的时候先做别的
    s = game_at(230, mult=0.6)  # 火箭学还没有，别说「太空项目 0/4」
    assert route.view(s).next.goal.id != "launch"


def test_there_is_always_a_next_goal_and_steps_only_go_forward():
    """从开局走到飞船出发：每一回合都有一件事可做，第几步只会往前。"""
    index = -1
    for turn in range(2, 340, 14):
        kw = {"launched": min(4, (turn - 275) // 12), "flown": max(0, turn - 325)} if turn >= 275 else {}
        v = route.view(game_at(turn, mult=0.9, **kw))
        assert v.index >= index and v.next is not None, turn
        index = v.index
    assert index == 4


def test_first_turn_has_a_goal():
    s = game_at(1)
    v = route.view(s)
    assert v.index == 0 and v.next.goal.id in ("army", "city2", "scout")
    s.facts.techs, s.facts.civics = set(), set()
    ks = route.next_keys(s, "科技")  # 一项科技都没有时也认得路
    assert [k.type for k in ks][:2] == ["TECH_WRITING", "TECH_CURRENCY"] and "CIVIC_POLITICAL_PHILOSOPHY" in [k.type for k in ks]
    s.overview.turn = 90  # 这时候还是空的，就是没读到
    assert route.next_keys(s, "科技") == [] and route.view(s).goals


def test_goal_names_the_cities_that_lack_it():
    s = game_at(120, mult=1.0)
    for c in s.cities[:4]:
        c.districts = ["DISTRICT_CITY_CENTER"]
        c.buildings = ["MONUMENT"]
        c.currently_building = "nothing"
    g = goal(s, "campus")
    assert not g.done and g.lack[0] == s.cities[0].name and g.count.endswith("座")
    s.cities[0].currently_building = "DISTRICT_CAMPUS"
    g = goal(s, "campus")
    assert g.extra == f"{s.cities[0].name}正在造" and s.cities[0].name not in g.lack


def test_culture_goals_name_the_neighbours():
    s = game_at(200, "文化")
    assert goal(s, "partners").lack == ["希腊", "罗马"] and goal(s, "borders").lack == ["蒙古", "罗马"]
    s = game_at(250, "文化")
    assert "希腊" in goal(s, "visitors").extra


def test_missing_data_is_not_a_failure():
    s = game_at(150)
    s.extras = s.race = s.governors = s.facts = None
    for kind in route.KINDS:
        v = route.view(s, kind)
        assert any(g.done is None for st in route.stages(s, kind)[1] for g in st)
        assert v.next is None or v.next.goal


# ---------------- 选哪条


def test_newcomers_get_science_unless_the_civ_says_otherwise():
    assert route.recommend(game_at(10)) == "科技"
    s = game_at(10)
    s.civ.civ_type = "CIVILIZATION_FRANCE"
    assert route.recommend(s) == "文化"
    s.civ.civ_type = "CIVILIZATION_SCYTHIA"  # 擅长打仗的，也先劝新手走科技，并说清楚为什么
    assert route.recommend(s) == "科技" and "更擅长打仗" in route.why_this(s, "科技")
    s.civ.civ_type = "CIVILIZATION_GERMANY"
    s.extras.victory_on.remove("VICTORY_TECHNOLOGY")
    assert route.recommend(s) != "科技" and "没有开" in route.why_not(s, "科技")


def test_religion_gets_impossible():
    s = game_at(20)
    s.overview.religions_founded = s.overview.religions_max = 4
    assert "抢光" in route.why_not(s, "宗教") and "宗教" not in dict(route.fits(s))
    s = game_at(140)
    assert "来不及" in route.why_not(s, "宗教")
    s.overview.our_religion = "新教"
    assert route.possible(s, "宗教")


def test_player_choice_sticks_and_auto_settles():
    t = coach.Tracker()
    s = game_at(20)
    t.observe(s)
    assert s.route == "科技" and s.route_auto
    t.set_route("文化")
    t.observe(s)
    assert s.route == "文化" and not s.route_auto
    late = game_at(90)
    t.observe(late)
    assert late.route == "文化"
    t.set_route(None)
    t.observe(late)
    assert late.route_auto


def test_route_leads_the_other_advice():
    """选了路线以后，区域、科技、政策的倾向都跟着变。"""
    from civ6_advisor.civs import profile_of

    assert profile_of(game_at(60, "文化")).focus[0] == "文化"
    assert profile_of(game_at(60, "科技")).focus[0] == "科技"
    faith = profile_of(game_at(20, "宗教"))
    assert faith.focus[0] == "宗教" and faith.religion == "必需"


# ---------------- 跨回合的记录


def test_history_follows_reloads_and_new_games(tmp_path):
    p = tmp_path / "games" / "current.json"
    t = coach.Tracker(p)
    for turn in (10, 11, 12, 13):
        s = game_at(turn)
        s.seed = "甲"
        t.observe(s)
    assert [h.turn for h in t.history()] == [10, 11, 12, 13]
    old = game_at(11)
    old.seed = "甲"
    t.observe(old)  # 读了旧存档：后来的不算
    assert [h.turn for h in t.history()] == [10, 11]
    again = coach.Tracker(p)
    assert [h.turn for h in again.history()] == [10, 11]
    new = game_at(12)
    new.seed = "乙"
    again.observe(new)  # 换了一局
    assert [h.turn for h in again.history()] == [12] and len(list(p.parent.glob("*.json"))) == 2


def test_review_compares_with_the_line_and_the_last_game(tmp_path):
    p = tmp_path / "current.json"
    (tmp_path / "上一局.json").write_text(json.dumps({"log": [[i, 3.0, 2.0, 1.0, 1, 3, 9] for i in range(1, 60)]}), encoding="utf-8")
    t = coach.Tracker(p)
    t.data.update(demo_tracker().data)
    s = mock_situation()
    t.observe(s)
    text = t.review(s)
    assert "第 50 回合：科技 11（一般 8）" in text and "上一局这时候是 3、2、1" in text
    assert "科技路线走到第 2 步" in text and "信仰一够就选了万神殿" not in text


def test_broken_old_records_are_ignored(tmp_path):
    p = tmp_path / "current.json"
    (tmp_path / "坏的.json").write_text("{", encoding="utf-8")
    (tmp_path / "旧版.json").write_text('{"log": [[1, 2]]}', encoding="utf-8")
    p.write_text('{"log": [[1, 2], [3, 1.0, 1.0, 1.0, 1, 2, 3]], "last_turn": 3}', encoding="utf-8")
    t = coach.Tracker(p)
    assert [h.turn for h in t.history()] == [3] and t.last_game() == []


# ---------------- 哪样慢、先补什么


def test_catching_up_names_what_is_missing():
    s = game_at(130, mult=0.6)
    for c in s.cities:
        c.buildings = [b for b in c.buildings if "LIBRARY" not in b and "UNIVERSITY" not in b]
        c.currently_building = "UNIT_ARCHER"
    why = catchup.reasons(s, "sci")
    assert any("缺图书馆" in w and s.cities[0].name in w for w in why)
    s.cities[1].districts = ["DISTRICT_CITY_CENTER"]
    s.cities[2].districts = ["DISTRICT_CITY_CENTER"]
    assert any("还没有学院区" in w for w in catchup.reasons(s, "sci"))


def test_catching_up_mentions_the_policy_only_when_it_fits():
    s = game_at(170, mult=0.6)
    assert any("自然哲学" in w for w in catchup.reasons(s, "sci"))
    s.government.slots[0].current_policy = "POLICY_NATURAL_PHILOSOPHY"
    assert not any("自然哲学" in w for w in catchup.reasons(s, "sci"))
    late = game_at(320)  # 推完「阶级斗争」它就过时了
    assert not any("自然哲学" in w for w in catchup.reasons(late, "sci"))


def test_late_game_does_not_push_new_cities():
    assert "补齐更划算" in catchup.reasons(game_at(200, mult=0.6), "cities")[0]


# ---------------- 收官提醒


def test_checkpoint_only_now_and_then():
    assert find(game_at(100), "第 100 回合小结") and not find(game_at(110), "小结")
    f = find(game_at(150, mult=0.6), "小结")
    assert "慢" in f.title and f.action.startswith("先补这几样")


def test_space_race_step_by_step():
    s = game_at(280)  # 有火箭学，还没造宇航中心
    f = find(s, "没有在生产", s.cities[0].name)
    assert "宇航中心" in f.action and "要平地" in f.action and not find(s, "可以造宇航中心了")  # 首都空着：那条里已经说了
    s.cities[0].currently_building = "UNIT_ARCHER"
    f = find(s, "可以造宇航中心了")
    assert f and s.cities[0].name in f.title
    s = game_at(300, launched=1)
    assert not find(s, "宇航中心空着")
    s.cities[0].currently_building = "BUILDING_BANK"
    f = find(s, "宇航中心空着")
    assert f and "登月" in f.title
    s = game_at(330, launched=4, flown=5)
    assert find(s, "快去研究")
    s.facts.techs.add("TECH_OFFWORLD_MISSION")
    assert find(s, "飞船在路上", "激光站")


def test_space_city_gets_the_project_not_a_library():
    s = game_at(300, launched=1)
    f = next(f for f in analyze(s) if f.tag == "production" and s.cities[0].name in f.title)
    assert "登月" in f.action


def test_congress_is_announced_two_turns_early():
    s = game_at(180, "外交")
    s.race.congress_in, s.race.turn = 5, 180
    assert not find(s, "世界议会")
    s.race.congress_in = 2
    f = find(s, "世界议会还有 2 回合开")
    assert f and "免费" in f.action
    next(r for r in s.extras.victory if r.name == "希腊").diplomatic = 17
    f = find(s, "世界议会还有 2 回合开")
    assert f.priority == 1 and "希腊" in f.action


def test_time_limit_only_when_it_will_not_make_it():
    s = game_at(460, mult=0.4, launched=0)
    f = find(s, "离回合上限还有 40 回合")
    assert f and "分数" in f.detail
    s = game_at(460, launched=4, flown=45)
    assert not find(s, "离回合上限")


def test_other_way_when_blocked_or_much_closer():
    s = game_at(150, "宗教")
    s.extras.victory_on.remove("VICTORY_RELIGIOUS")
    assert find(s, "宗教胜利走不通了")
    s = game_at(200, "征服")
    next(r for r in s.extras.victory if r.id == 0).diplomatic = 16
    assert find(s, "你离外交胜利更近")


def test_conquest_points_at_a_capital():
    f = find(game_at(80, "征服"), "下一个目标")
    assert f and "哈拉和林" in f.title and f.plots
    assert any("攻城" in r for c in [game_at(80, "征服")] for f in analyze(c) if f.tag == "production" for r in [f.action])


def test_rivals_about_to_win_says_how_to_stop_them():
    s = game_at(300)
    s.race.launched[2] = 3
    f = find(s, "希腊", "科技胜利")
    assert f and "间谍" in f.action
    pct = {name: p for name, kind, p, _ in victory.rivals_close(s) if kind == "科技"}
    assert 55 <= pct["希腊"] <= 70


def test_own_science_progress_moves_before_the_first_launch():
    a, b = (next(r for r in victory.routes(game_at(t)) if r.kind == "科技").pct for t in (60, 200))
    assert 0 < a < b < 50


def test_what_matters_most_comes_first():
    s = game_at(300, launched=1)
    s.cities[0].currently_building = "BUILDING_BANK"
    fs = analyze(s)
    assert fs == sorted(fs, key=order)
    cats = [f.category for f in fs if f.priority == 1]
    assert cats.index("路线") < cats.index("城市")


def test_great_people_worth_grabbing_depend_on_the_route():
    who = "GREAT_PERSON_INDIVIDUAL_WERNHER_VON_BRAUN"
    assert gp_tip(who) and gp_star(who, "科技") and not gp_star(who, "文化")
    assert gp_star("GREAT_PERSON_INDIVIDUAL_HYPATIA", "文化") and not gp_star("GREAT_PERSON_INDIVIDUAL_NOBODY")


# ---------------- 解析、AI 简报


def test_race_lines_survive_junk():
    r = race.parse_race(["PROJECT|PROJECT_LAUNCH_MARS_BASE|1800|0|0|TECH_NANOTECHNOLOGY", "PROJECT|PROJECT_LAUNCH_EARTH_SATELLITE|900|1|0|TECH_ROCKETRY",
                         "PROJECT|坏的", "LIMIT|501", "LIMIT|x", "CONGRESS|12", "VISITORS|1|3|1|0"], 50)
    assert [p.type.split("_")[2] for p in r.launches] == ["EARTH", "MARS"] and r.last_turn == 500
    assert r.congress(55) == 7 and r.congress(80) == 0 and r.visitors[0].open_borders


def test_tree_lines_survive_junk():
    t = tree.parse_tree(["NODE|TECH_A|50|10|0|ERA_ANCIENT|", "NODE|TECH_B|80|0|1|ERA_ANCIENT|TECH_A", "NODE|坏的", "别的"])
    assert set(t.nodes) == {"TECH_A", "TECH_B"} and t.nodes["TECH_B"].needs == ("TECH_A",)
    assert not tree.parse_tree([])


def test_ai_gets_the_route():
    s = game_at(170, mult=0.6)
    text = full_brief(s, analyze(s))
    assert "玩家这局的胜利路线：科技胜利" in text and "进入现代" in text and "能补的" in text
    s.route = None
    assert "胜利路线：" not in full_brief(s, analyze(s))


def test_english_leftovers_use_the_game_names():
    """文明攻略里没译出来的英文名：按类型名换成游戏里的中文，认不出的原样留着。"""
    try:
        assert names.from_english("插 Manoeuvre 和 Colonisation") == "插 演习 和 殖民"
        assert names.from_english("Retainers") == "Retainers"
        names.use_game_names({"POLICY_RETAINERS": "侍从", "UNIT_CREE_OKIHTCITAW": "奥基奇塔", "UNIT_INCA_WARAKAQ": "投石手"})
        assert names.from_english("Retainers，Okihtcitaw，Warak'aq，Their Finest Hour") == "侍从，奥基奇塔，投石手，Their Finest Hour"
    finally:
        names.use_game_names({})


def test_names_follow_the_players_game():
    """路线、问答里写死的名字，换成玩家游戏里的叫法。"""
    try:
        names.use_game_names({"DISTRICT_SPACEPORT": "航天中心", "TECH_ROCKETRY": "火箭技术", "POLICY_NATURAL_PHILOSOPHY": "自然哲学家"})
        assert names.localize("在宇航中心造") == "在航天中心造"
        assert names.localize("研究「火箭学」，插「自然哲学」") == "研究「火箭技术」，插「自然哲学家」"
        s = game_at(260)
        s.tech.available_techs = [t for t in s.tech.available_techs if t.tech_type != "TECH_ROCKETRY"]
        assert any("火箭技术" in g.text for g in route.view(s).goals + route.view(s).owed) or route.type_name("TECH_ROCKETRY") == "火箭技术"
    finally:
        names.use_game_names({})
