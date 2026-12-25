"""Claude 桌面版里的军师：连着假的游戏真的问一遍；没人问就把连接让出来。"""

import asyncio

import pytest
from simgame import FakeTuner, SimGame

from civ6_advisor import link, server, steplog


@pytest.fixture
def srv(monkeypatch, tmp_path):
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))
    monkeypatch.setattr(steplog, "_write", lambda line: None)
    for k in ("GAP_MIN", "GAP_MAX"):
        monkeypatch.setattr(link, k, 0.0)
    for k, v in {"_game": None, "_cache": None, "_closer": None, "_used_at": 0.0, "MOCK": False}.items():
        monkeypatch.setattr(server, k, v)

    def run(fn, before=lambda g: None):
        async def go():
            async with FakeTuner(SimGame()) as t:
                before(t.game)
                monkeypatch.setenv("CIV6_PORT", str(t.port))
                try:
                    return await fn(t)
                finally:
                    await server._close_game()

        return asyncio.run(asyncio.wait_for(go(), 40))

    return run


def test_answers_and_then_frees_the_connection(srv, monkeypatch):
    async def go(t):
        text = await server.suggest_next_moves()
        assert "第 60 回合" in text and "长沙" in text
        assert "长沙" in await server.get_cities_detail()
        assert "UNIT_BUILDER" in await server.get_production_options(65536)
        assert t.connections == 1 and server._game.conn.is_connected
        server._closer.cancel()  # 前面慢慢问不算闲着；从这里开始才把「没人问」缩短到零点几秒
        server._closer = None
        monkeypatch.setattr(server, "IDLE_CLOSE", 0.3)
        server._get_game()
        await asyncio.sleep(1.2)
        assert not server._game.conn.is_connected and t.clean == 1  # 没人问了：正常断开，悬浮窗就能连
        assert "UNIT_BUILDER" in await server.get_production_options(65536) and t.connections == 2  # 再问会重新连

    srv(go)


@pytest.mark.parametrize("setup,words", [
    (lambda g: setattr(g, "states", SimGame.MENU), "还没进入对局"),
    (lambda g: g.do("ACTIVE = false"), "其他文明"),
])
def test_says_why_it_cannot_read(srv, setup, words):
    async def go(t):
        text = await server.get_situation_brief()
        assert words in text and "原始错误" not in text

    srv(go, setup)


def test_no_game_running(srv, monkeypatch):
    async def go(t):
        monkeypatch.setenv("CIV6_PORT", "1")
        text = await server.suggest_next_moves()
        assert "连不上文明6" in text and "Tuner" in text

    srv(go)


def test_brief_command_closes_properly(srv, capsys):
    async def go(t):
        await server._cli_brief()
        await asyncio.sleep(0.1)
        assert t.clean == 1 and t.reset == 0

    srv(go)
    assert "长沙" in capsys.readouterr().out


def test_every_tool_works_against_the_game(srv):
    async def go(t):
        s = server
        calls = [s.suggest_next_moves(), s.suggest_next_moves("军事"), s.get_situation_brief(), s.get_threat_report(), s.get_cities_detail(),
                 s.get_production_options(65536), s.get_tech_civic_options(), s.get_diplomacy_overview(), s.get_government(), s.get_units_detail(),
                 s.get_builder_tasks(), s.get_settle_spots(), s.get_district_placement(65536, "DISTRICT_HOLY_SITE"), s.get_victory_progress(),
                 s.search_knowledge("学院区"), s.get_entry("忠诚度")]
        for c in calls:
            name = c.__qualname__
            text = await c
            assert text and "读取失败" not in text and "没有" not in text[:3], (name, text[:200])
        assert t.game.cost()["writes"] == 0

    srv(go)
