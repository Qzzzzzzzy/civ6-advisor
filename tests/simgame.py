"""假的文明6：在本机开一个端口，说 Tuner 的协议，用真的 Lua 执行军师发来的每一条查询。

比 real_format.py（直接返回准备好的文本）更底层：连接、分包、编号、回合检查、Lua 代码本身都会真的跑到。
还能模拟各种倒霉情况：回复被拆成碎片、夹杂模组打印的东西、迟迟不回、读到一半断开、换了存档。
"""

import asyncio
import random
import struct
import threading
from pathlib import Path

import pytest

lupa = pytest.importorskip("lupa")
try:
    from lupa import lua51 as rt
except ImportError:  # pragma: no cover
    rt = lupa

from civ6_advisor import names as nm

HERE = Path(__file__).parent

TECHS = [
    "TECH_POTTERY", "TECH_ANIMAL_HUSBANDRY", "TECH_MINING", "TECH_SAILING", "TECH_ASTROLOGY", "TECH_IRRIGATION", "TECH_WRITING",
    "TECH_ARCHERY", "TECH_MASONRY", "TECH_BRONZE_WORKING", "TECH_THE_WHEEL", "TECH_CURRENCY", "TECH_CELESTIAL_NAVIGATION",
    "TECH_HORSEBACK_RIDING", "TECH_IRON_WORKING", "TECH_SHIPBUILDING", "TECH_MATHEMATICS", "TECH_CONSTRUCTION", "TECH_ENGINEERING",
    "TECH_APPRENTICESHIP", "TECH_MACHINERY", "TECH_EDUCATION", "TECH_STIRRUPS", "TECH_MILITARY_TACTICS", "TECH_MILITARY_ENGINEERING",
    "TECH_CASTLES", "TECH_CARTOGRAPHY", "TECH_GUNPOWDER"] + [f"TECH_LATER_{i}" for i in range(49)]
TECHS += ["TECH_ROCKETRY", "TECH_SATELLITES", "TECH_NANOTECHNOLOGY", "TECH_SMART_MATERIALS", "TECH_OFFWORLD_MISSION"]
CIVICS = [
    "CIVIC_CODE_OF_LAWS", "CIVIC_CRAFTSMANSHIP", "CIVIC_FOREIGN_TRADE", "CIVIC_MILITARY_TRADITION", "CIVIC_STATE_WORKFORCE",
    "CIVIC_EARLY_EMPIRE", "CIVIC_MYSTICISM", "CIVIC_GAMES_RECREATION", "CIVIC_POLITICAL_PHILOSOPHY", "CIVIC_DRAMA_POETRY",
    "CIVIC_MILITARY_TRAINING", "CIVIC_DEFENSIVE_TACTICS", "CIVIC_RECORDED_HISTORY", "CIVIC_THEOLOGY", "CIVIC_NAVAL_TRADITION",
    "CIVIC_FEUDALISM", "CIVIC_CIVIL_SERVICE"] + [f"CIVIC_LATER_{i}" for i in range(44)]
# 类型、近战、远程、射程、造价、前置科技、特色单位的特质、升级成什么
UNITS = [
    ("UNIT_SETTLER", 0, 0, 0, 80, None, None, None), ("UNIT_BUILDER", 0, 0, 0, 50, None, None, None),
    ("UNIT_TRADER", 0, 0, 0, 40, None, None, None), ("UNIT_SCOUT", 10, 0, 0, 30, None, None, None),
    ("UNIT_WARRIOR", 20, 0, 0, 40, None, None, "UNIT_SWORDSMAN"), ("UNIT_SLINGER", 5, 15, 1, 35, None, None, "UNIT_ARCHER"),
    ("UNIT_ARCHER", 15, 25, 2, 60, "TECH_ARCHERY", None, "UNIT_CROSSBOWMAN"),
    ("UNIT_NUBIAN_PITATI", 17, 30, 2, 70, "TECH_ARCHERY", "TRAIT_NUBIA", None),
    ("UNIT_SPEARMAN", 25, 0, 0, 65, "TECH_BRONZE_WORKING", None, None), ("UNIT_SWORDSMAN", 35, 0, 0, 90, "TECH_IRON_WORKING", None, None),
    ("UNIT_CROSSBOWMAN", 30, 40, 2, 180, "TECH_MACHINERY", None, None), ("UNIT_SPY", 0, 0, 0, 225, "TECH_LATER_9", None, None),
]
UNITS += [(f"UNIT_{k}", 40, 0, 0, 200, f"TECH_LATER_{i % 49}", None, None) for i, k in enumerate(nm.UNITS)
          if f"UNIT_{k}" not in {u[0] for u in UNITS}]
UNITS += [(f"UNIT_UNIQUE_{i}", 40, 0, 0, 200, TECHS[i % 60], f"TRAIT_{i}", None) for i in range(100)]
WONDERS = "STONEHENGE PYRAMIDS HANGING_GARDENS ORACLE COLOSSUS PETRA GREAT_LIBRARY".split()
# 类型、造价、前置科技、所属区域、是不是奇观、特质
BUILDINGS = [
    ("BUILDING_PALACE", 0, "TECH_LATER_48", "DISTRICT_CITY_CENTER", False, None), ("BUILDING_MONUMENT", 60, None, "DISTRICT_CITY_CENTER", False, None),
    ("BUILDING_GRANARY", 65, "TECH_POTTERY", "DISTRICT_CITY_CENTER", False, None), ("BUILDING_WALLS", 80, "TECH_MASONRY", "DISTRICT_CITY_CENTER", False, None),
    ("BUILDING_LIBRARY", 90, "TECH_WRITING", "DISTRICT_CAMPUS", False, None), ("BUILDING_UNIVERSITY", 250, "TECH_EDUCATION", "DISTRICT_CAMPUS", False, None)]
BUILDINGS += [(f"BUILDING_{w}", 220, TECHS[i + 2], None, True, None) for i, w in enumerate(WONDERS)]
BUILDINGS += [(f"BUILDING_{k}", 300, f"TECH_LATER_{i % 49}", "DISTRICT_CITY_CENTER", False, None) for i, k in enumerate(nm.BUILDINGS)
              if f"BUILDING_{k}" not in {b[0] for b in BUILDINGS}]
BUILDINGS += [(f"BUILDING_UNIQUE_{i}", 100, TECHS[i % 60], None, False, f"TRAIT_{i}") for i in range(80)]
DISTRICTS = [
    ("DISTRICT_CITY_CENTER", None, None, False), ("DISTRICT_CAMPUS", "TECH_POTTERY", None, True), ("DISTRICT_HOLY_SITE", "TECH_ASTROLOGY", None, True),
    ("DISTRICT_COMMERCIAL_HUB", "TECH_CURRENCY", None, True), ("DISTRICT_ENCAMPMENT", "TECH_BRONZE_WORKING", None, True),
    ("DISTRICT_THEATER", None, "CIVIC_DRAMA_POETRY", True), ("DISTRICT_AQUEDUCT", "TECH_ENGINEERING", None, False),
    ("DISTRICT_INDUSTRIAL_ZONE", "TECH_APPRENTICESHIP", None, True), ("DISTRICT_HARBOR", "TECH_CELESTIAL_NAVIGATION", None, True)]
LUX = "IVORY SILK WINE SPICES SUGAR TEA COFFEE COTTON DYES FURS INCENSE JADE MARBLE SALT SILVER DIAMONDS CITRUS".split()
RESOURCES = [(f"RESOURCE_{r}", "BONUS", None, None) for r in "WHEAT RICE CATTLE SHEEP DEER BANANAS STONE COPPER".split()]
RESOURCES += [(f"RESOURCE_{r}", "LUXURY", None, None) for r in LUX]
RESOURCES += [("RESOURCE_HORSES", "STRATEGIC", "TECH_ANIMAL_HUSBANDRY", None), ("RESOURCE_IRON", "STRATEGIC", "TECH_BRONZE_WORKING", None),
              ("RESOURCE_NITER", "STRATEGIC", "TECH_MILITARY_ENGINEERING", None), ("RESOURCE_COAL", "STRATEGIC", "TECH_LATER_5", None),
              ("RESOURCE_ANTIQUITY_SITE", "ARTIFACT", None, "CIVIC_LATER_20")]
POLICIES = [("POLICY_URBAN_PLANNING", "SLOT_ECONOMIC", None), ("POLICY_ILKUM", "SLOT_ECONOMIC", None), ("POLICY_DISCIPLINE", "SLOT_MILITARY", None),
            ("POLICY_AGOGE", "SLOT_MILITARY", None), ("POLICY_COLONIZATION", "SLOT_ECONOMIC", None), ("POLICY_CARAVANSARIES", "SLOT_ECONOMIC", None),
            ("POLICY_MANEUVER", "SLOT_MILITARY", None), ("POLICY_DIPLOMATIC_LEAGUE", "SLOT_DIPLOMATIC", None), ("POLICY_REVELATION", "SLOT_GREAT_PERSON", None)]
POLICIES += [(f"POLICY_LATER_{i}", "SLOT_ECONOMIC", None) for i in range(110)]


def cn_names() -> dict[str, str]:
    out = {f"UNIT_{k}": v for k, v in nm.UNITS.items()} | {f"BUILDING_{k}": v for k, v in nm.BUILDINGS.items()}
    out |= {f"DISTRICT_{k}": v for k, v in nm.DISTRICTS.items()} | {f"RESOURCE_{k}": v for k, v in nm.RESOURCES.items()}
    return out | nm.TECH_CIVIC_CN | {"ERA_CLASSICAL": "古典时代", "ERA_ANCIENT": "远古时代"}


# civ6-mcp 的开发记录里写明的：有些接口只在其中一个环境里有
ONLY_ONE_SIDE = ("InGame.Culture.GetTurnsLeftOnCurrentCivic", "GameCore_Tuner.Culture.GetTurnsToProgressCivic",
                 "GameCore_Tuner.Culture.GetCulturalProgress", "GameCore_Tuner.BuildQueue.CanProduce")


class SimGame:
    """游戏本体：两个 Lua 环境共用一个世界。"""

    MENU = ["Main State", "Options", "MainMenu", "FrontEnd"]
    PLAY = ["Main State", "DebugHotloadCache", "GameCore_Tuner", "WorldInput", "SaveGameMenu", "InGame", "SaveGameMenu"]

    def __init__(self, mode="gathering_storm", missing=(), names=None):
        self.lua = rt.LuaRuntime(unpack_returned_tuples=True)
        g = self.g = self.lua.globals()
        T = self.lua.table_from

        def deep(rows):
            return T([T([False if v is None else v for v in r]) for r in rows])

        g.CFG = T({"mode": mode, "missing": T({m: True for m in (*ONLY_ONE_SIDE, *missing)}), "names": T(cn_names() | (names or {})), "width": 84, "height": 54,
                   "techs": T(TECHS), "civics": T(CIVICS), "units": deep(UNITS), "buildings": deep(BUILDINGS), "districts": deep(DISTRICTS),
                   "resources": deep(RESOURCES), "policies": deep(POLICIES)})
        self._out: list[str] = []
        g.print = lambda *a: self._out.append("\t".join(str(x) for x in a))
        self.lua.execute((HERE / "sim_world.lua").read_text(encoding="utf-8"))
        self.states = list(self.PLAY)
        self.log: list[tuple[str, str]] = []  # 执行过的（环境、代码）

    def do(self, code: str):
        """直接改世界：测试里用来模拟玩家操作。"""
        return self.lua.execute(code)

    def cost(self) -> dict[str, int]:
        c = self.g.COUNT
        return {"calls": c.calls, "rows": c.rows, "writes": c.writes}

    def reset_cost(self) -> None:
        self.do("COUNT.calls, COUNT.rows, COUNT.writes = 0, 0, 0 for k in pairs(COUNT.by) do COUNT.by[k] = nil end")

    def run(self, index: int, code: str) -> list[str]:
        """返回要发回去的消息内容。"""
        name = self.states[index] if index < len(self.states) else ""
        self.log.append((name, code))
        if name not in ("GameCore_Tuner", "InGame"):
            return ["ERR:Runtime Error: attempt to index global 'Game' (a nil value)"]
        self._out.clear()
        try:
            err = self.g.EXEC(name, code)
        except UnicodeDecodeError:  # 报错文字在汉字中间被截断
            err = "ERR:Syntax Error"
        msgs = [f"O\x00{name}: {ln}" for ln in self._out]
        return msgs + ([err] if err else [])


class FakeTuner:
    """游戏的 Tuner 端口。game 给 SimGame 或任何有 states / run(index, code) 的东西。"""

    def __init__(self, game, *, chunk=False, noise=False, delay=0.0):
        self.game, self.chunk, self.noise, self.delay = game, chunk, noise, delay
        self.rng = random.Random(1)
        self.hang_on = ""  # 命令里有这段文字就先不回，等 release
        self.drop_on = ""  # 命令里有这段文字就回一半断开
        self.lose_line_on = ""  # 命令里有这段文字就漏掉一行
        self.mod_errors = False  # 模组的脚本老在报错
        self.lose_on = ""  # 命令里有这段文字就当没收到（读档时正在执行的那条就是这样）
        self.release = asyncio.Event()
        self.answer_app = True
        self.connections = self.refused = 0
        self.clean = self.reset = 0  # 对方正常关闭 / 突然掐断
        self.overlaps = 0  # 上一条还没回就来了新的
        self.asked: list[str] = []
        self._live = 0
        self._server = None
        self._writers: set = set()

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        for w in list(self._writers):
            w.close()
        self._server.close()

    async def _send(self, w, payload: str, tag=3):
        data = payload.encode() + b"\x00"
        raw = struct.pack("<Ii", len(data), tag) + data
        if not self.chunk:
            w.write(raw)
        else:  # 拆成碎片，头和身子分开到
            while raw:
                n = self.rng.randint(1, 9)
                w.write(raw[:n])
                raw = raw[n:]
                await w.drain()
                if self.rng.random() < .2:
                    await asyncio.sleep(0)
        await w.drain()

    async def _serve(self, r, w):
        if self._live:  # 真游戏同一时间只接受一个
            self.refused += 1
            w.close()
            return
        self.connections += 1
        self._live += 1
        self._writers.add(w)
        w.busy = False
        todo: asyncio.Queue = asyncio.Queue()

        async def work():  # 和真游戏一样，一条一条按顺序处理
            while True:
                await self._reply(w, await todo.get())

        worker = asyncio.ensure_future(work())
        try:
            while True:
                n, _tag = struct.unpack("<Ii", await r.readexactly(8))
                req = (await r.readexactly(n)).rstrip(b"\x00").decode()
                if req.startswith("CMD:"):
                    self.overlaps += w.busy
                    w.busy = True
                todo.put_nowait(req)
        except asyncio.IncompleteReadError:
            self.clean += 1
        except ConnectionError:
            self.reset += 1
        finally:
            worker.cancel()
            self._live -= 1
            self._writers.discard(w)
            w.close()

    async def _reply(self, w, req: str):
        try:
            self.asked.append(req[:4])
            if self.delay:
                await asyncio.sleep(self.delay)
            if req.startswith("APP:"):
                if self.answer_app:
                    await self._send(w, "Civ6 Sid Meier's Civilization 6 C:\\Games", 4)
                return
            if req.startswith("LSQ:"):
                await self._send(w, "\x00".join(t for i, s in enumerate(self.game.states) for t in (str(i), s)), 4)
                return
            _, idx, code = req.split(":", 2)
            if self.lose_on and self.lose_on in code:
                self.lose_on = ""
                return
            if self.hang_on and self.hang_on in code:
                await self.release.wait()
            msgs = self.game.run(int(idx), code)
            w.busy = False  # 执行完了；剩下的只是把输出发回去
            if self.lose_line_on and self.lose_line_on in code and len(msgs) > 2:
                del msgs[1]
                self.lose_line_on = ""
            if self.drop_on and self.drop_on in code:
                for m in msgs[: len(msgs) // 2]:
                    await self._send(w, m)
                self.drop_on = ""
                w.close()
                return
            if self.mod_errors:
                await self._send(w, "ERR:Runtime Error: SomeMod.lua:12: attempt to index a nil value")
            for i, m in enumerate(msgs):
                if self.noise and i % 3 == 0:
                    await self._send(w, "O\x00InGame: TETHYS OCEAN 12 13")
                    await self._send(w, "O\x00SomeMod: @@999:1:别人的编号")
                await self._send(w, m)
            await self._send(w, "")  # 每条命令后面的空回执
        except (ConnectionError, RuntimeError):
            pass
        finally:
            w.busy = w.busy and not req.startswith("CMD:")


class TunerThread:
    """把 FakeTuner 放在自己的线程里跑，给有自己事件循环的代码（悬浮窗的后台线程）连。"""

    def __init__(self, game, **kw):
        self.loop = asyncio.new_event_loop()
        self._t = threading.Thread(target=self.loop.run_forever, daemon=True)
        self._t.start()

        async def up():
            return await FakeTuner(game, **kw).__aenter__()

        self.tuner = asyncio.run_coroutine_threadsafe(up(), self.loop).result(5)
        self.port = self.tuner.port

    def call(self, fn):
        """在它的线程里改状态。"""
        async def go():
            return fn(self.tuner)

        return asyncio.run_coroutine_threadsafe(go(), self.loop).result(5)

    def close(self):
        asyncio.run_coroutine_threadsafe(self.tuner.__aexit__(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._t.join(5)
