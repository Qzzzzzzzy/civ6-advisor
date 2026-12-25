"""和游戏之间的连接：一次一条、收全才算、好好告别。用假的 Tuner 端口真的走一遍 TCP。"""

import asyncio
import contextlib

import pytest
from simgame import FakeTuner, SimGame

from civ6_advisor import link as lk
from civ6_advisor import steplog
from civ6_advisor.guard import CORE_FLAG, CoreBusy, TurnBusy, parse_tick
from civ6_advisor.single import LinkLock, LinkTaken

END = 'print("---END---")'


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    monkeypatch.setattr(steplog, "_write", lambda line: None)
    monkeypatch.setattr(lk, "QUERY_TIMEOUT", 0.6)
    monkeypatch.setattr(lk, "READ_TIMEOUT", 0.6)
    monkeypatch.setattr(lk, "ASK_TIMEOUT", 0.6)
    monkeypatch.setattr(lk, "LATE_WAIT", 0.2)
    monkeypatch.setattr(lk, "BYE_WAIT", 0.5)
    monkeypatch.setattr(lk, "ERR_GRACE", 0.1)
    monkeypatch.setenv("CIV6_ADVISOR_HOME", str(tmp_path))


@contextlib.asynccontextmanager
async def session(**kw):
    async with FakeTuner(SimGame(), **kw) as t:
        c = lk.GameLink("127.0.0.1", t.port)
        try:
            yield t, c
        finally:
            await c.disconnect()


def go(coro):
    return asyncio.run(asyncio.wait_for(coro, 30))


def count(n: int) -> str:
    return f'for i = 1, {n} do print("行" .. i) end {END}'


def test_reads_whole_answer_even_in_pieces_with_noise():
    async def run():
        async with session(chunk=True, noise=True) as (t, c):
            assert await c.execute_write(count(40), 5) == [f"行{i}" for i in range(1, 41)]
            assert await c.execute_read(count(3), 5) == ["行1", "行2", "行3"]
            assert c.foreign > 0 and c.stale > 0  # 游戏和模组自己打印的都丢掉了
            assert t.connections == 1 and t.overlaps == 0

    go(run())


def test_connects_once_and_waits_at_the_main_menu(monkeypatch):
    """在主菜单时保持同一个连接慢慢问，不反复断开重连。"""
    monkeypatch.setattr(lk, "MENU_GAP_MIN", 0.05)

    async def run():
        async with session() as (t, c):
            t.game.states = SimGame.MENU
            for _ in range(8):
                with pytest.raises(lk.NotInGame):
                    await c.tick_lines()
                await asyncio.sleep(0.03)
            assert t.connections == 1 and 2 <= t.asked.count("LSQ:") < 8  # 越问越慢
            t.game.states = SimGame.PLAY
            await asyncio.sleep(0.4)
            assert parse_tick(await c.tick_lines()).turn == 60
            assert t.connections == 1

    go(run())


def test_never_sends_while_the_last_one_is_unanswered():
    async def run():
        async with session() as (t, c):
            await c.tick_lines()
            t.hang_on = "行"
            with pytest.raises(lk.GameSlow):
                await c.execute_write(count(2), 0.3)
            sent = len(t.asked)
            with pytest.raises(lk.GameSlow):  # 还没回：接着等，不塞新的
                await c.execute_write(count(5))
            assert len(t.asked) == sent and t.overlaps == 0 and t.connections == 1
            t.release.set()
            t.hang_on = ""
            assert len(await c.execute_write(count(5))) == 5  # 迟到的那条收掉以后恢复正常，结果没有混进来
            assert t.overlaps == 0 and t.connections == 1

    go(run())


def test_missing_line_is_not_accepted_as_an_answer():
    async def run():
        async with session() as (t, c):
            t.lose_line_on = "行"
            assert len(await c.execute_write(count(6))) == 6  # 缺了行，自动重读一次
            assert [x for x in t.asked if x == "CMD:"] == ["CMD:"] * 2

    go(run())


def test_lost_connection_names_what_was_being_read_and_is_not_retried():
    async def run():
        async with session() as (t, c):
            await c.tick_lines()
            t.drop_on = "行"
            with steplog.step("对手情报"), pytest.raises(lk.ConnectionLost) as e:
                await c.execute_write(count(9))
            assert e.value.during == "对手情报" and c.lost_reads == ["对手情报"]
            assert len(await c.execute_write(count(2))) == 2  # 下次再读会重新连
            assert t.connections == 2

    go(run())


def test_says_goodbye_properly():
    """退出时对方收到的是正常关闭，不是突然掐断；正在读的那条也先等它回来。"""
    async def run():
        async with session(delay=0.15) as (t, c):
            await c.tick_lines()
            task = asyncio.ensure_future(c.execute_write(count(200)))
            await asyncio.sleep(0.05)
            task.cancel()  # 读到一半退出
            await asyncio.sleep(0)
            await c.disconnect()
            await asyncio.sleep(0.05)
            assert t.clean == 1 and t.reset == 0 and not c.is_connected
            assert c.lost_reads == [] and c.losses == 0  # 自己关的不算断开

    go(run())


def test_quitting_while_the_game_hangs_remembers_what_hung(monkeypatch):
    monkeypatch.setattr(lk, "HUNG_SECONDS", 0.5)

    async def run():
        async with session() as (t, c):
            await c.tick_lines()
            t.hang_on = "行"
            with steplog.step("外交"), pytest.raises(lk.GameSlow):
                await c.execute_write(count(2), 0.3)
            await c.disconnect()
            assert c.lost_reads == ["外交"]

    go(run())


def test_gives_up_on_a_connection_that_never_answers(monkeypatch):
    monkeypatch.setattr(lk, "STUCK_SECONDS", 0.7)

    async def run():
        async with session() as (t, c):
            await c.tick_lines()
            t.hang_on = "行"
            with pytest.raises(lk.GameSlow):
                await c.execute_write(count(2), 0.3)
            with pytest.raises(lk.ConnectionLost):
                await c.execute_write(count(2))
            t.hang_on = ""
            t.release.set()
            await asyncio.sleep(0.05)
            assert len(await c.execute_write(count(2))) == 2 and t.connections == 2

    go(run())


def test_notices_a_command_that_got_lost(monkeypatch):
    """读档时正在执行的那条不会有结果：不用干等，也不用重连。"""
    monkeypatch.setattr(lk, "PING_AFTER", 0.5)

    async def run():
        async with session() as (t, c):
            await c.tick_lines()
            t.lose_on = "行"
            with pytest.raises(lk.GameSlow):
                await c.execute_write(count(2), 0.3)
            t.game.states = ["Main State", "Mods", "InGame", "GameCore_Tuner"]
            assert len(await c.execute_write(count(2), 0.3)) == 2 and c.ingame_index == 2
            assert t.connections == 1 and t.overlaps == 0

    go(run())


def test_finds_the_new_lua_states_after_loading_a_save():
    async def run():
        async with session() as (t, c):
            assert len(await c.execute_write(count(2))) == 2
            t.game.states = ["Main State", "Mods", "InGame", "GameCore_Tuner", "WorldInput", "Options"]  # 编号全变了
            c.states_stale = True
            assert len(await c.execute_write(count(2))) == 2
            t.game.states = SimGame.PLAY  # 又变了，这次没人告诉它：回复里写着是哪个环境，自己发现
            assert len(await c.execute_write(count(2))) == 2
            assert c.ingame_index == 5 and t.connections == 1

    go(run())


def test_other_way_of_writing_the_context_name():
    """回复里的环境名写法和我们想的不一样：核对两次对不上就不核对了，不能因此永远读不到。"""
    async def run():
        async with session() as (t, c):
            real = t.game.run
            t.game.run = lambda i, code: [m.replace("InGame:", "WorldInput:") for m in real(i, code)]
            assert len(await c.execute_write(count(2))) == 2
            assert parse_tick(await c.tick_lines()).turn == 60

    go(run())


def test_lua_errors_do_not_break_the_connection():
    async def run():
        async with session() as (t, c):
            with pytest.raises(lk.LuaError, match="attempt to call"):
                await c.execute_write("Game.NoSuchThing()")
            with pytest.raises(lk.LuaError):
                await c.execute_write("这不是代码(")
            assert len(await c.execute_write(count(2))) == 2 and t.connections == 1

    go(run())


def test_errors_from_mods_are_not_ours():
    """别的脚本报错也会发到连接里，不能算到我们头上（不然会白白换成备用读法）。"""
    async def run():
        async with session() as (t, c):
            t.mod_errors = True
            assert len(await c.execute_write(count(3))) == 3
            with pytest.raises(lk.LuaError):  # 真是我们的错还是会报
                await c.execute_write("Game.NoSuchThing()")

    go(run())


def test_turn_and_core_checks_happen_inside_the_game():
    async def run():
        async with session() as (t, c):
            t.game.do("BUSY = true")
            tick = parse_tick(await c.tick_lines())
            assert tick.mine and tick.core == 1 and tick.seed == "4242"
            # 还没见过它「不忙」：这个标志不可信，不能因此读不到东西
            assert len(await c.execute_write(count(2))) == 2
            t.game.do("BUSY = false")
            tick = parse_tick(await c.tick_lines())
            c.saw(tick.core, tick.msgs)
            assert CORE_FLAG in c.flags and not tick.busy(c.flags)
            t.game.do("BUSY = true")
            task = asyncio.ensure_future(c.execute_write(count(2)))
            await asyncio.sleep(0.4)
            assert not task.done()  # 游戏在忙：等着
            t.game.do("BUSY = false")
            assert len(await task) == 2
            t.game.do("ACTIVE = false")
            with pytest.raises(TurnBusy):
                await c.execute_write(count(2))
            assert not parse_tick(await c.tick_lines()).mine

    go(run())


def test_core_busy_forever_gives_up(monkeypatch):
    monkeypatch.setattr(lk, "CORE_WAIT", 0.4)

    async def run():
        async with session() as (t, c):
            c.flags.add(CORE_FLAG)
            t.game.do("BUSY = true")
            with pytest.raises(CoreBusy):
                await c.execute_write(count(2))

    go(run())


def test_port_taken_by_something_else():
    async def run():
        async def web(r, w):  # 比如 4318 也是 OpenTelemetry 的默认端口
            await r.read(10)
            w.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            await w.drain()

        srv = await asyncio.start_server(web, "127.0.0.1", 0)
        c = lk.GameLink("127.0.0.1", srv.sockets[0].getsockname()[1])
        with pytest.raises((lk.NotCiv, lk.GameSlow)):
            await c.tick_lines()
        await c.disconnect()
        srv.close()

    go(run())


def test_nobody_home():
    async def run():
        c = lk.GameLink("127.0.0.1", 1)
        with pytest.raises(ConnectionError, match="连不上"):
            await c.tick_lines()
        assert not c.is_connected

    go(run())


def test_only_one_advisor_at_a_time():
    async def run():
        async with session() as (t, a):
            await a.tick_lines()
            b = lk.GameLink("127.0.0.1", t.port)
            with pytest.raises(LinkTaken, match="另一个军师"):
                await b.tick_lines()
            assert t.connections == 1 and t.refused == 0  # 根本没去抢
            await a.disconnect()
            await b.tick_lines()  # 前一个退出以后就能连
            await b.disconnect()

    go(run())


def test_lock_file_problems_do_not_stop_us(tmp_path):
    blocker = tmp_path / "x"
    blocker.write_text("")
    lock = LinkLock(folder=blocker)  # 文件夹建不出来
    lock.acquire()
    lock.release()


def test_pause_between_queries_lets_the_game_breathe():
    async def run():
        async with session(delay=0.08) as (t, c):
            await c.execute_write(count(1))
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            await c.execute_write(count(1))
            assert loop.time() - t0 >= 0.13  # 自己用了 0.08，前面还歇了和上一条差不多久

    go(run())
