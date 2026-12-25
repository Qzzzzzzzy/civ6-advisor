"""别在游戏最忙的时候读数据。

军师通过 Tuner 在游戏进程里执行查询。玩家点了「下一回合」以后，游戏正在处理 AI 的回合，
这时候去读城市、单位，读到一半对象可能已经没了，是游戏闪退（EXCEPTION_ACCESS_VIOLATION）的高危时刻。
所以每条查询前都先看一眼是不是轮到玩家：不是就什么都不读，直接返回。
"""

from __future__ import annotations

from civ_mcp.lua._helpers import SENTINEL

BUSY = "CIV6ADV_BUSY"

GUARD_LUA = (
    "do local ok, act = pcall(function() return Players[Game.GetLocalPlayer()]:IsTurnActive() end) "
    f'if ok and act == false then print("{BUSY}") print("{SENTINEL}") return end end\n'
)

# 轮询用：只问第几回合、是不是轮到我，几乎没有开销
TICK_LUA = (
    "local id = Game.GetLocalPlayer() local act = 1 "
    "pcall(function() if Players[id]:IsTurnActive() == false then act = 0 end end) "
    f'print("TICK|" .. tostring(id) .. "|" .. tostring(Game.GetCurrentGameTurn()) .. "|" .. act) print("{SENTINEL}")'
)


class TurnBusy(Exception):
    """现在不是玩家的回合，等轮到玩家再读。"""

    def __init__(self):
        super().__init__("游戏正在处理其他文明的回合，等轮到你再读")


def install(conn) -> None:
    """给连接的两个执行方法加上检查。重复调用无副作用。"""
    if getattr(conn, "_civ6_guarded", False):
        return
    conn._civ6_raw_write = conn.execute_write  # 轮询走这个，不加检查
    for name in ("execute_read", "execute_write"):
        def make(orig):
            async def guarded(code, *a, **kw):
                out = await orig(GUARD_LUA + code, *a, **kw)
                if out and out[0].strip() == BUSY:
                    raise TurnBusy
                return out

            return guarded

        setattr(conn, name, make(getattr(conn, name)))
    conn._civ6_guarded = True


def parse_tick(lines: list[str]) -> tuple[int, bool] | None:
    """(回合, 是否轮到玩家)；还没进对局返回 None。"""
    for ln in lines:
        p = ln.split("|")
        if p[0] == "TICK" and len(p) >= 4 and p[1].isdigit() and p[2].isdigit():
            return int(p[2]), p[3] == "1"
    return None
