"""连接的压力测试：随机地卡住、断开、漏行、换存档、中途打断，看有没有读错、插队、突然掐断。"""

import asyncio
import random

import pytest
from simgame import FakeTuner, SimGame

from civ6_advisor import link as lk
from civ6_advisor import steplog

SCENARIOS = 25
END = 'print("---END---")'
_game = None  # 建一局假游戏要几十毫秒，大家共用


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    monkeypatch.setattr(steplog, "_write", lambda line: None)
    for k, v in {"QUERY_TIMEOUT": .12, "READ_TIMEOUT": .12, "ASK_TIMEOUT": .12, "LATE_WAIT": .05, "BYE_WAIT": .3, "STUCK_SECONDS": .4, "HUNG_SECONDS": .3,
                 "CORE_WAIT": .3, "ERR_GRACE": .05, "GAP_MIN": 0, "GAP_MAX": .001, "MENU_GAP_MIN": .01, "PING_AFTER": .2}.items():
        monkeypatch.setattr(lk, k, v)
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))


async def scenario(seed: int) -> dict:
    global _game
    r = random.Random(seed)
    _game = _game or SimGame()
    _game.states = SimGame.PLAY
    _game.do("ACTIVE, BUSY = true, false")
    ok = bad = 0
    async with FakeTuner(_game, chunk=r.random() < .4, noise=r.random() < .5, delay=r.choice([0, 0, .002])) as t:
        c = lk.GameLink("127.0.0.1", t.port)
        for step in range(r.randint(6, 14)):
            tag = f"问{seed}_{step}"
            n = r.randint(1, 30)
            code = f'for i = 1, {n} do print("{tag}:" .. i) end {END}'
            fault = r.random()
            if fault < .08:
                t.hang_on = tag
            elif fault < .16:
                t.drop_on = tag
            elif fault < .24:
                t.lose_line_on = tag
            elif fault < .28:
                t.lose_on = tag
            elif fault < .34:
                t.game.states = r.choice([SimGame.PLAY, ["Main State", "InGame", "GameCore_Tuner"], SimGame.MENU])
            elif fault < .4:
                t.game.do("ACTIVE = not ACTIVE")
            elif fault < .46 and t.hang_on:
                t.release.set()
                t.hang_on = ""
            try:
                if r.random() < .15:
                    task = asyncio.ensure_future(c.execute_write(code, .1))
                    await asyncio.sleep(r.random() * .01)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    continue
                run = c.execute_write if r.random() < .8 else c.execute_read
                got = await run(code, .1)
                assert got == [f"{tag}:{i}" for i in range(1, n + 1)]  # 要么完整、是这一条的，要么报错
                ok += 1
            except (lk.GameSlow, ConnectionError, lk.TurnBusy, lk.LuaError, lk.WrongState, lk.Incomplete, lk.Unanswered):
                bad += 1
        t.release.set()
        await c.disconnect()
        await asyncio.sleep(.02)
        assert not c.is_connected and t._live == 0
        return {"ok": ok, "bad": bad, "overlaps": t.overlaps, "reset": t.reset, "refused": t.refused}


def run_many(seeds) -> dict:
    async def go():
        total: dict = {}
        for s in seeds:
            for k, v in (await asyncio.wait_for(scenario(s), 30)).items():
                total[k] = total.get(k, 0) + v
        return total

    return asyncio.run(go())


def test_survives_bad_luck():
    t = run_many(range(SCENARIOS))
    assert t["ok"] > SCENARIOS and t["bad"] > 5  # 两种情况都真的发生了
    assert t["overlaps"] == t["reset"] == t["refused"] == 0
