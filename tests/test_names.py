"""建议里的名字用玩家自己游戏里的叫法。"""

from civ6_advisor import gamenames, names


def test_own_names_until_the_game_is_read():
    assert names.unit_cn("UNIT_BUILDER") == "建造者" and names.localize("造神庙") == "造神庙"


def test_game_names_win():
    names.use_game_names({"UNIT_BUILDER": "工人", "BUILDING_TEMPLE": "寺庙", "RESOURCE_SILK": "蚕丝", "TECH_MINING": "采矿"})
    assert names.unit_cn("UNIT_BUILDER") == names.production_cn("UNIT_BUILDER") == "工人"
    assert names.production_cn("BUILDING_TEMPLE") == "寺庙" and names.resource_cn("SILK") == "蚕丝"
    assert names.type_name("TECH_MINING") == "采矿"
    assert names.unit_cn("UNIT_WARRIOR") == "勇士"  # 游戏里没读到的仍用自带的


def test_sentences_follow_too():
    names.use_game_names({"BUILDING_TEMPLE": "寺庙", "UNIT_SPEARMAN": "矛兵", "UNIT_PIKEMAN": "长枪兵", "UNIT_BUILDER": "建造者",
                          "BUILDING_TEMPLE_ARTEMIS": "阿尔忒弥斯神庙"})
    assert names.localize("先造神庙，再出枪兵") == "先造寺庙，再出矛兵"
    assert names.localize("长枪兵克骑兵") == "长枪兵克骑兵"  # 名字里包含另一个名字，不能只换一半
    assert names.localize("阿尔忒弥斯神庙") == "阿尔忒弥斯神庙"
    once = names.localize("先造神庙")
    assert names.localize(once) == once  # 再来一遍不会越换越歪


def test_everyday_words_are_left_alone():
    names.use_game_names({"BUILDING_MARKET": "集市", "UNIT_TRADER": "商队", "BUILDING_LIBRARY": "图书馆"})
    assert names.localize("市场上商人很多") == "市场上商人很多"  # 又是名字又是平常说的词，句子里不动
    assert names.production_cn("BUILDING_MARKET") == "集市"  # 单独当名字用时照样换


def test_untranslated_keys_are_ignored():
    got = gamenames.parse_names(["NM|UNIT_A=甲|UNIT_B=LOC_UNIT_B_NAME|BUILDING_C= 丙 |UNIT_D=UNIT_D|", "别的", "NM|"])
    assert got == {"UNIT_A": "甲", "BUILDING_C": "丙"}


def test_cache_survives_restart_and_bad_files(tmp_path, monkeypatch):
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    assert gamenames.load() == ""
    gamenames.save("1.0|zh|200", {"UNIT_BUILDER": "工人"})
    names.use_game_names({})
    assert gamenames.load() == "1.0|zh|200" and names.unit_cn("BUILDER") == "工人"
    gamenames.cache_file().write_text("坏了", encoding="utf-8")
    assert gamenames.load() == ""


def test_read_from_the_game_once(monkeypatch, tmp_path):
    from test_sim import with_game

    from civ6_advisor import link, steplog

    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    monkeypatch.setattr(steplog, "_write", lambda line: None)
    monkeypatch.setattr(link, "GAP_MIN", 0.0)
    monkeypatch.setattr(link, "GAP_MAX", 0.0)

    async def go(t, game):
        t.game.do("CFG.names.UNIT_BUILDER = '工人' GameInfo.Units.UNIT_BUILDER.Name = '工人'")
        await game.tick()
        assert await game.get_names() is True
        assert names.unit_cn("BUILDER") == "工人" and names.production_cn("BUILDING_LIBRARY") == "图书馆"
        assert len(names.GAME) > 200 and t.game.cost()["writes"] == 0
        n = len(t.game.log)
        assert await game.get_names() is False
        assert len(t.game.log) == n + 1  # 只核对了一下版本
        t.game.do("local old = GameInfo.Policies GameInfo.Policies = setmetatable({}, {__call = function() local n = 0 return function() "
                  "n = n + 1 if n <= 3 then return {PolicyType = 'POLICY_MOD' .. n, Name = '模组' .. n} end end end})")
        assert await game.get_names() is True and names.GAME["POLICY_MOD1"] == "模组1"  # 装了模组：重读

    with_game(go)
