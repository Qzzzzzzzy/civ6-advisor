"""别在游戏最忙的时候读数据。

军师通过 Tuner 在游戏进程里执行查询。玩家点了「下一回合」以后，游戏正在处理 AI 的回合，
这时候去读城市、单位，读到一半对象可能已经没了，是游戏闪退（EXCEPTION_ACCESS_VIOLATION）的高危时刻。
所以每条查询前都先看两件事：
- 是不是轮到玩家。不是就什么都不读，这次作废。
- 游戏核心是不是正在计算（单位在移动、战斗在结算）。是就等一小会儿再读。
  用的是游戏自己的 UI.IsGameCoreBusy()：官方界面在算路径、算战斗之前也先问它。
"""

from __future__ import annotations

from typing import Iterable, NamedTuple

from civ_mcp.lua._helpers import SENTINEL

BUSY = "CIV6ADV_BUSY"  # 不是玩家的回合
CORE = "CIV6ADV_CORE"  # 是玩家的回合，但游戏核心正在忙

# 游戏自带的忙碌标志。只有在轮询里亲眼见过它变成「不忙」，才拿它当条件：
# 万一某个版本里它一直返回「忙」，军师不能因此什么都读不到
CORE_FLAG = "UI.IsGameCoreBusy()"
MSGS_FLAG = "UI.IsProcessingMessages()"


def guard_lua(flags: Iterable[str] = ()) -> str:
    """放在每条查询最前面的检查。flags 是已经确认好用的忙碌标志。"""
    out = (
        "do local ok, act = pcall(function() return Players[Game.GetLocalPlayer()]:IsTurnActive() end) "
        f'if ok and act == false then print("{BUSY}") print("{SENTINEL}") return end '
    )
    for f in flags:
        out += f'ok, act = pcall(function() return {f} end) if ok and act == true then print("{CORE}") print("{SENTINEL}") return end '
    return out + "end\n"


GUARD_LUA = guard_lua()

# 轮询用：只问第几回合、是不是轮到我、游戏忙不忙、是哪一局，几乎没有开销
TICK_LUA = (
    "local id = Game.GetLocalPlayer() local act, core, msgs, seed = 1, -1, -1, '' "
    "pcall(function() if Players[id]:IsTurnActive() == false then act = 0 end end) "
    f"pcall(function() core = {CORE_FLAG} and 1 or 0 end) "
    f"pcall(function() msgs = {MSGS_FLAG} and 1 or 0 end) "
    'pcall(function() seed = tostring(GameConfiguration.GetValue("GAME_SYNC_RANDOM_SEED")) end) '
    'print("TICK|" .. tostring(id) .. "|" .. tostring(Game.GetCurrentGameTurn()) .. "|" .. act .. "|" .. core '
    f'.. "|" .. msgs .. "|" .. seed) print("{SENTINEL}")'
)


class TurnBusy(Exception):
    """现在不是玩家的回合，等轮到玩家再读。"""

    def __init__(self, msg: str = "游戏正在处理其他文明的回合，等轮到你再读"):
        super().__init__(msg)


class CoreBusy(TurnBusy):
    """是玩家的回合，但游戏一直在忙，过一会儿再读。"""

    def __init__(self):
        super().__init__("游戏正在忙，过几秒再读")


class Tick(NamedTuple):
    turn: int
    mine: bool  # 轮到玩家了
    core: int = -1  # 游戏核心：1 在忙，0 不忙，-1 这个版本读不到
    msgs: int = -1  # 正在处理消息，同上
    seed: str = ""  # 这一局的随机种子，用来认出换了存档

    def busy(self, flags: Iterable[str]) -> bool:
        return (CORE_FLAG in flags and self.core == 1) or (MSGS_FLAG in flags and self.msgs == 1)


def _int(s: str) -> int | None:
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_tick(lines: list[str]) -> Tick | None:
    """还没进对局返回 None。"""
    for ln in lines:
        p = ln.split("|")
        if p[0] != "TICK" or len(p) < 4:
            continue
        pid, turn = _int(p[1]), _int(p[2])
        if pid is None or pid < 0 or turn is None or turn < 0:
            continue
        core, msgs = (_int(p[4]), _int(p[5])) if len(p) > 5 else (-1, -1)
        return Tick(turn, _int(p[3]) == 1, -1 if core is None else core, -1 if msgs is None else msgs,
                    p[6] if len(p) > 6 else "")
    return None
