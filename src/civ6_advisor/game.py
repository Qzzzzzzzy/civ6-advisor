"""只读游戏门面 + 局势快照采集。

ReadOnlyGame 只暴露白名单里的读取方法，从结构上保证军师不会替玩家下命令。
civ6-mcp 的 GameState 同时包含读和写；这里不直接把它交给 MCP 层。
"""

from __future__ import annotations

import inspect
import logging
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any

from civ_mcp import lua as lq
from civ_mcp.connection import LuaError
from civ_mcp.game_state import GameState

from civ6_advisor import gamenames, names, steplog
from civ6_advisor import queries as q
from civ6_advisor.civ_info import CIV_IDENTITY_LUA, CivIdentity, parse_identity
from civ6_advisor.extras import EXTRAS_LUA, Extras, parse_extras
from civ6_advisor.facts import FACTS_LUA, EmpireFacts, parse_facts
from civ6_advisor.guard import Tick, TurnBusy, parse_tick
from civ6_advisor.link import GameLink, GameSlow, NotInGame, Unanswered, WrongState
from civ6_advisor.names import is_idle
from civ6_advisor.precise import PRECISE_LUA, Precise, normalize, parse_precise
from civ6_advisor.race import RACE_LUA, Race, parse_race
from civ6_advisor.skips import ESSENTIAL, Skips
from civ6_advisor.tree import TREE_LUA, Tree, parse_tree

log = logging.getLogger(__name__)

# 允许调用的 GameState 方法（全部是只读查询）→ 给玩家看的名字
READ_ONLY_METHODS = {
    "get_game_overview": "概况",
    "get_cities": "城市",
    "get_units": "单位",
    "get_threat_scan": "附近的敌人",
    "get_tech_civics": "科技市政",
    "get_diplomacy": "外交",
    "get_notifications": "游戏通知",
    "get_rival_snapshot": "对手情报",
    "get_policies": "政体政策",
    "get_governors": "总督",
    "get_city_states": "城邦",
    "get_victory_progress": "胜利进度",
    "list_city_production": "可造列表",
    "get_district_advisor": "区域选址",
    "get_global_settle_scan": "新城址",
    "get_builder_tasks": "建造者任务",
    "get_pantheon_status": "万神殿",
    # 军师自己的查询
    "get_civ_identity": "文明能力",
    "get_facts": "领土和资源",
    "get_precise": "宜居度和晋升",
    "get_extras": "商路伟人交易",
    "get_hints": "游戏顾问",
    "get_tree": "科技树",
    "get_race": "胜利条件",
    "get_sync": "你的操作",
    "get_names": "名字",
}

TOO_SLOW = 2.5  # 哪一项两次都让游戏停这么多秒，就不值得读了
EXPLORE_EVERY = 10  # 探索度每几回合算一次（要扫地图）
SLOW_EVERY = 3  # 对手情报、商路伟人交易、胜利条件每几回合读一次
TREE_EVERY = 8  # 科技树的花费换时代才变，隔久一点读


class ReadOnlyGame:
    """GameState 的只读包装。访问白名单外的方法会直接报错。"""

    def __init__(self, host: str = "127.0.0.1", port: int = 4318, conn: GameLink | None = None, skips: Skips | None = None):
        self._gs = GameState(conn or GameLink(host, port))
        self.skips = skips if skips is not None else Skips.default()
        self._plain: set[str] = set()  # 军师自己的查询在这个游戏版本里跑不通，改用 civ6-mcp 的
        self.heavy: dict[str, int] = {}  # 读得太慢的那几项 → 慢了几次。只管这次运行
        self.last_tick: Tick | None = None
        self.epoch = 0  # 换一局加一
        self.sig = ""  # 游戏版本、语言、几张表的行数，见 gamenames.py
        self._forget()

    @property
    def conn(self) -> GameLink:
        return self._gs.conn

    def _forget(self) -> None:
        """换了一局：以前记住的都不算数。"""
        self.epoch += 1
        self._civ: CivIdentity | None = None
        self._pantheon = None
        self._explored: tuple[int, int, int] | None = None  # 回合、已探索、陆地总数
        self._slow: dict[str, tuple[int, Any]] = {}
        self.conn.raw.clear()

    async def close(self) -> None:
        await self.conn.disconnect()
        self.note_losses()

    def describe(self) -> dict[str, str]:
        """写进诊断报告的连接情况。"""
        c = self.conn
        t = self.last_tick
        return {
            "连接": ("连着" if c.is_connected else "没连上") + f"，断过 {c.losses} 次，丢掉别人的输出 {c.foreign} 行、迟到的 {c.stale} 行",
            "游戏": re.split(r"[A-Za-z]:\\|/", c.identity or "没连上过")[0].strip()  # 后面跟着安装路径，不写进报告
            + (f"，{m[0]}" if (m := re.search(r"Win64\w+", c.identity)) else "")  # Win64EOS 是 Epic 版
            + (f"，版本和语言 {self.sig}" if self.sig else ""),
            "回合状态": str(tuple(t)) if t else "没读到",
            "忙碌标志": "、".join(sorted(c.flags)) or "没见过「不忙」，没启用",
            "换了备用读法": "、".join(sorted(self._plain)) or "没有",
            "跳过不读": "、".join(self.skips.labels()) or "没有",
            "游戏里的名字": f"{len(names.GAME)} 个",
        }

    def note_losses(self) -> list[str]:
        """读到一半断开的那几项记下来，以后先不读。返回这次新记的。"""
        lost, self.conn.lost_reads = self.conn.lost_reads, []
        for label in lost:
            self.skips.add(label)
        return lost

    async def tick(self) -> Tick | None:
        """第几回合、是不是轮到玩家、忙不忙。轮询只用这个，不扫地图。还没进对局返回 None。"""
        conn = self.conn
        try:
            t = parse_tick(await conn.tick_lines())
        except (LuaError, WrongState, Unanswered):
            conn.states_stale = True  # 正在换存档，或者退回了主菜单
            return None
        except NotInGame:
            return None
        if t is None:
            return None
        old, self.last_tick = self.last_tick, t
        if old is not None and (t.seed != old.seed or t.turn < old.turn):
            self._forget()
            conn.states_stale = True
        if t.mine:
            conn.saw(t.core, t.msgs)
        return t

    # ------------------------------------------------------------ 读

    async def _read(self, label: str, lua: str, parse):
        with steplog.step(label):
            return parse(await self.conn.execute_write(lua, timeout=8.0))

    async def _own(self, label: str, lua: str, parse, fallback):
        """先用军师自己的查询；这个游戏版本缺接口、跑不通，就换成 civ6-mcp 的，之后不再试。"""
        if label not in self._plain:
            try:
                return await self._read(label, lua, parse)
            except (LuaError, ValueError, IndexError) as e:
                self._plain.add(label)
                steplog.note(f"「{label}」换成备用读法：{str(e)[:160]}")
        with steplog.step(label + "（备用）"):
            return await fallback()

    async def get_civ_identity(self) -> CivIdentity | None:
        """文明/领袖类型和能力。一局里不会变，只读一次。"""
        if self._civ is None:
            self._civ = await self._read("文明能力", CIV_IDENTITY_LUA, parse_identity)
        return self._civ

    async def get_facts(self) -> EmpireFacts:
        """已研究科技/市政 + 领土内可见资源的改良状态。"""
        return await self._read("领土和资源", FACTS_LUA, parse_facts)

    async def get_extras(self, turn: int = 0) -> Extras:
        """贸易路线、大人物、战略资源、奢侈品、交易到期。"""
        return await self._read("商路伟人交易", EXTRAS_LUA, lambda lines: parse_extras(lines, turn))

    async def get_precise(self) -> Precise:
        """宜居度净值、可晋升单位、万神殿价格、总督可升头衔。"""
        return await self._read("宜居度和晋升", PRECISE_LUA, parse_precise)

    async def get_hints(self) -> q.Hints:
        """游戏自带顾问的推荐。"""
        return await self._read("游戏顾问", q.HINTS_LUA, q.parse_hints)

    async def get_tree(self) -> Tree:
        """科技树和市政树：前置、花费、进度。"""
        return await self._read("科技树", TREE_LUA, parse_tree)

    async def get_race(self, turn: int = 0) -> Race:
        """太空项目、回合上限、世界议会、旅游、别国首都。"""
        return await self._read("胜利条件", RACE_LUA, lambda lines: parse_race(lines, turn))

    async def get_sync(self) -> dict[str, str]:
        """玩家做了什么的指纹，用来判断哪几项要重读。几秒问一次，不记日志。"""
        return q.parse_sync(await self.conn.quiet(q.SYNC_LUA, READ_ONLY_METHODS["get_sync"]))

    async def get_names(self) -> bool:
        """把游戏里的各种名字读下来，建议里用一样的叫法。版本、语言、模组没变就用上次存的。返回有没有换。"""
        label = READ_ONLY_METHODS["get_names"]
        if label in self.skips:
            return False
        sig = self.sig = await self._read(label, gamenames.SIG_LUA, gamenames.parse_sig)
        if sig and sig == gamenames.load():
            return False
        table: dict[str, str] = {}
        for tables in gamenames.GROUPS:
            table |= await self._read(label, gamenames.group_lua(tables), gamenames.parse_names)
        if len(table) < 100:  # 没读全，不用
            return False
        gamenames.save(sig, table)
        names.use_game_names(table)
        return True

    async def get_game_overview(self) -> lq.GameOverview:
        """概况。探索度要扫地图，隔几回合才算一次。"""
        turn = self.last_tick.turn if self.last_tick else -1
        due = self._explored is None or turn < 0 or not 0 <= turn - self._explored[0] < EXPLORE_EVERY
        o = await self._read("概况", q.overview_query(explore=due), lq.parse_overview_response)
        if o.total_land:
            self._explored = (o.turn, o.explored_land, o.total_land)
        elif self._explored:
            o.explored_land, o.total_land = self._explored[1:]
        return o

    async def get_cities(self):
        async def plain():
            return lq.parse_cities_response(await self.conn.execute_write(q.fallback_cities()))

        return await self._own("城市", q.CITIES_LUA, lq.parse_cities_response, plain)

    async def get_units(self) -> list[lq.UnitInfo]:
        async def plain():
            return lq.parse_units_response(await self.conn.execute_write(q.fallback_units()))

        return await self._own("单位", q.UNITS_LUA, lq.parse_units_response, plain)

    async def get_threat_scan(self) -> list[lq.ThreatInfo]:
        return await self._own("附近的敌人", q.THREATS_LUA, lq.parse_threat_scan_response, self._gs.get_threat_scan)

    async def get_tech_civics(self) -> lq.TechCivicStatus:
        return await self._own("科技市政", q.TECH_LUA, lq.parse_tech_civics_response, self._gs.get_tech_civics)

    async def get_global_settle_scan(self) -> list[lq.SettleCandidate]:
        return await self._own("新城址", q.SETTLE_LUA, lq.parse_settle_advisor_response, self._gs.get_global_settle_scan)

    async def get_pantheon_status(self):
        """选过以后不会再变，不用每回合读。"""
        if self._pantheon is None:
            with steplog.step("万神殿"):
                st = await self._gs.get_pantheon_status()
            if not st.has_pantheon:
                return st
            self._pantheon = st
        return self._pantheon

    async def slow(self, key: str, turn: int, fetch, fresh: bool = False, every: int = SLOW_EVERY):
        """变化慢的数据：隔几回合才读一次，中间沿用。"""
        got = self._slow.get(key)
        if got and not fresh and 0 <= turn - got[0] < every:
            return got[1]
        val = await fetch()
        self._slow[key] = (turn, val)
        return val

    def __getattr__(self, name: str) -> Any:
        if name not in READ_ONLY_METHODS:
            raise AttributeError(f"军师模式只允许读取，禁止调用 {name}")
        fn = getattr(self._gs, name)
        if not inspect.iscoroutinefunction(fn):
            return fn

        async def logged(*a, **kw):
            with steplog.step(READ_ONLY_METHODS[name] + (f"({', '.join(map(str, a))})" if a else "")):
                return await fn(*a, **kw)

        return logged


@dataclass
class Situation:
    """某一时刻的完整局势快照（只含玩家可见的信息）。"""

    overview: lq.GameOverview
    cities: list[lq.CityInfo] = field(default_factory=list)
    units: list[lq.UnitInfo] = field(default_factory=list)
    threats: list[lq.ThreatInfo] = field(default_factory=list)
    tech: lq.TechCivicStatus | None = None
    diplomacy: list[lq.CivInfo] = field(default_factory=list)
    notifications: list[lq.GameNotification] = field(default_factory=list)
    rivals: list[lq.RivalSnapshot] = field(default_factory=list)
    government: lq.GovernmentStatus | None = None
    governors: lq.GovernorStatus | None = None
    envoys: lq.EnvoyStatus | None = None
    civ: CivIdentity | None = None
    settle_spots: list[lq.SettleCandidate] = field(default_factory=list)  # 只在有开拓者时读取
    production_options: dict[int, list[lq.ProductionOption]] = field(default_factory=dict)  # 空闲城市，有钱时还有其他城市
    facts: EmpireFacts | None = None  # 已研究科技 + 资源改良状态（建造者和科技推荐共用）
    district_spots: dict = field(default_factory=dict)  # city_id -> (区域类型, [DistrictPlacement 最多 3 个])
    pantheon: object | None = None  # lq.PantheonStatus：有没有万神殿、可选信仰
    playstyle: str | None = None  # 玩家开启的流派 id（playstyles.py），None = 常规推荐
    extras: Extras | None = None  # 贸易路线、大人物、资源库存、交易（每隔几回合读一次，中间沿用）
    hints: q.Hints | None = None  # 游戏自带顾问的推荐
    tree: Tree | None = None  # 科技树和市政树（隔几回合读一次）
    race: Race | None = None  # 太空项目、回合上限、世界议会、旅游（隔几回合读一次）
    route: str | None = None  # 走哪条胜利路线（route.py），None = 按文明自己的倾向
    route_auto: bool = True  # 路线是军师挑的，不是玩家自己选的
    history: list = field(default_factory=list)  # 这局每回合的产出（coach.Tracker 记的），算快慢和预计回合用
    seed: str = ""  # 这一局的随机种子，同一局的存档都一样；空 = 没读到
    pantheon_cost: int = 25  # 选万神殿要多少信仰（随游戏速度变）
    free_swap: bool = False  # 本回合刚完成市政：换政策卡免费（coach.Tracker 跨回合比较得出）
    errors: list[str] = field(default_factory=list)  # 部分查询失败时记录
    skipped: list[str] = field(default_factory=list)  # 以前读到一半游戏断开过，这次没读的
    taken_at: float = field(default_factory=time.time)


MAX_PROD_CITIES = 8
MAX_DISTRICT_ADVICE = 2  # 每回合最多查几座城的区域选址（游戏侧也有调用上限）
BUY_GOLD = 120  # 金币不到这个数什么也买不起，不用读不空闲的城市能造什么


class _Grab:
    """把读到的东西放进局势里。单项失败不影响整体；连接层面的问题直接往上抛，再读也没用。"""

    def __init__(self, game: ReadOnlyGame, sit: Situation):
        self.game, self.sit = game, sit

    def skip(self, method: str) -> bool:
        label = READ_ONLY_METHODS[method]
        if getattr(self.game, "heavy", {}).get(label, 0) >= 2:
            note = f"{label}：每次读都会让游戏停好几秒，这次运行不读它了"
            if note not in self.sit.errors:
                self.sit.errors.append(note)
            return True
        if label not in getattr(self.game, "skips", ()):
            return False
        if label not in self.sit.skipped:
            self.sit.skipped.append(label)
        return True

    async def get(self, method: str, fetch=None):
        """读一项；读不到返回 None。fetch 不写就是同名方法。"""
        if self.skip(method):
            return None
        errors, pre = self.sit.errors, READ_ONLY_METHODS[method] + "："
        errors[:] = [e for e in errors if not e.startswith(pre)] if method != "list_city_production" else errors
        conn = getattr(self.game, "conn", None)
        try:
            if conn is not None:
                conn.last_cost = 0.0  # 沿用上次的那几项没有真的去读
            val = await (fetch or getattr(self.game, method))()
            if conn is not None:
                self._weigh(READ_ONLY_METHODS[method], conn.last_cost)
            return val
        except (TurnBusy, GameSlow, ConnectionError):
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("采集 %s 失败: %s", method, e, exc_info=not isinstance(e, LuaError))
            errors.append(f"{pre}{e}")
            return None

    def _weigh(self, label: str, cost: float) -> None:
        """这一项让游戏停了多久。偶尔慢一次不算，两次都慢以后就不读了。"""
        if cost > TOO_SLOW and label not in ESSENTIAL:
            self.game.heavy[label] = self.game.heavy.get(label, 0) + 1

    async def put(self, attr: str, method: str, fetch=None, pick=lambda v: v) -> None:
        v = await self.get(method, fetch)
        if v is not None:
            setattr(self.sit, attr, pick(v))


async def collect_situation(game: ReadOnlyGame, lite: bool = False, fresh: bool = False) -> Situation:
    """依次采集各项数据。

    一次只能跑一条查询，所以这里不并发。变化慢的几项隔几回合才读，fresh=True 时全部重读。
    lite=True（省心模式）：只读最基本的几项，跳过选址、区域、对手、商路伟人等较重的读取。
    """
    sit = Situation(overview=await game.get_game_overview())  # 这个失败就没法分析了，直接抛
    turn = sit.overview.turn
    tick = getattr(game, "last_tick", None)
    if isinstance(tick, Tick) and tick.seed != "nil":
        sit.seed = tick.seed
    g = _Grab(game, sit)
    await g.put("cities", "get_cities", pick=lambda r: r[0])
    await g.put("units", "get_units")
    await g.put("threats", "get_threat_scan")
    await g.put("tech", "get_tech_civics")
    await g.put("diplomacy", "get_diplomacy")
    await g.put("notifications", "get_notifications")
    if not lite:
        await g.put("rivals", "get_rival_snapshot", lambda: game.slow("rivals", turn, game.get_rival_snapshot, fresh))
    await g.put("government", "get_policies")
    await g.put("governors", "get_governors")
    await g.put("envoys", "get_city_states")
    await g.put("civ", "get_civ_identity")
    await g.put("facts", "get_facts")
    await g.put("pantheon", "get_pantheon_status")
    normalize(sit, await g.get("get_precise"))
    if not lite:
        await g.put("extras", "get_extras", lambda: _extras(game, sit, fresh))
        await g.put("race", "get_race", lambda: game.slow("race", turn, lambda: game.get_race(turn), fresh))
        await g.put("tree", "get_tree", lambda: game.slow(f"tree {sit.overview.era_name}", turn, game.get_tree, fresh, TREE_EVERY))
        await g.put("hints", "get_hints")
    await _production(g, lite)
    if not lite:
        await _settle(g)
        await _district_spots(g)
    return sit


async def _extras(game: ReadOnlyGame, sit: Situation, fresh: bool) -> Extras:
    """换了时代、或者着力点还没选，就不能沿用前几回合的。"""
    turn, era = sit.overview.turn, sit.overview.era_name
    old = game._slow.get("extras")
    stale = old is not None and (old[1][0] != era or old[1][1].ded_allowed > len(old[1][1].ded_active))

    async def read():
        return era, await game.get_extras(turn)

    return (await game.slow("extras", turn, read, fresh or stale))[1]


async def _production(g: _Grab, lite: bool = False) -> None:
    """读可生产列表（含金币价格），用来给出「能造的」「买得起的」。空闲城市和首都优先，最多 8 座。"""
    sit = g.sit
    if g.skip("list_city_production"):
        return

    def prio(c):
        capital = any(b.upper().removeprefix("BUILDING_") == "PALACE" for b in (c.buildings or []))
        return not is_idle(c.currently_building), not capital

    # 不空闲的城市只有在买得起东西、或者有区域打折时才用得上
    want_all = sit.overview.gold >= BUY_GOLD or bool(sit.extras and sit.extras.discounted())
    cities = [c for c in sorted(sit.cities, key=prio) if want_all or is_idle(c.currently_building)]
    for c in cities[:2 if lite else MAX_PROD_CITIES]:
        opts = await g.get("list_city_production", lambda c=c: g.game.list_city_production(c.city_id))
        if opts is not None:
            sit.production_options[c.city_id] = opts


async def _settle(g: _Grab) -> None:
    if any("SETTLER" in u.unit_type.upper() for u in g.sit.units):
        await g.put("settle_spots", "get_global_settle_scan", pick=lambda r: r[:5])


async def _district_spots(g: _Grab) -> None:
    """空闲城市如果推荐建区域，顺便查最佳地块（相邻加成最高的几个）。"""
    from civ6_advisor.production import suggest_for_city

    sit, n = g.sit, 0
    for c in sit.cities:
        if n >= MAX_DISTRICT_ADVICE:
            break
        if not is_idle(c.currently_building) or c.city_id in sit.district_spots:
            continue
        try:
            picks = suggest_for_city(sit, c)[:3]
        except Exception:  # noqa: BLE001
            continue
        d = next((p.item for p in picks if p.item.startswith("DISTRICT_")), None)
        if not d:
            continue
        n += 1
        res = await g.get("get_district_advisor", lambda c=c, d=d: g.game.get_district_advisor(c.city_id, d))
        if isinstance(res, list) and res:
            sit.district_spots[c.city_id] = (d, sorted(res, key=lambda r: -r.total_adjacency)[:3])


async def refresh_parts(game: ReadOnlyGame, old: Situation, changed: set[str], lite: bool = False) -> Situation:
    """玩家在这回合里动了手：只重读变了的那几项，其余沿用。changed 的取值见 queries.SYNC_LUA。"""
    sit = replace(old, errors=list(old.errors), skipped=list(old.skipped), district_spots=dict(old.district_spots),
                  production_options=dict(old.production_options), taken_at=time.time())
    g = _Grab(game, sit)
    await g.put("overview", "get_game_overview")
    if "cities" in changed:
        await g.put("cities", "get_cities", pick=lambda r: r[0])
    if "units" in changed or "cities" in changed:
        await g.put("units", "get_units")
        await g.put("threats", "get_threat_scan")
    if "tech" in changed:
        await g.put("tech", "get_tech_civics")
    if "government" in changed:
        await g.put("government", "get_policies")
    if "governors" in changed:
        await g.put("governors", "get_governors")
    if "envoys" in changed:
        await g.put("envoys", "get_city_states")
    if "pantheon" in changed:
        await g.put("pantheon", "get_pantheon_status")
    redone = {k for k in ("cities", "units", "tech", "government", "governors") if getattr(sit, k) is not getattr(old, k)}
    if redone & {"cities", "units", "governors"}:
        normalize(sit, await g.get("get_precise"), redone)
    elif redone:
        normalize(sit, None, redone)
    if "cities" in changed:
        idle = {c.city_id for c in sit.cities if is_idle(c.currently_building)}
        was = {c.city_id for c in old.cities if is_idle(c.currently_building)}
        sit.district_spots = {k: v for k, v in sit.district_spots.items() if k in idle}
        for cid in idle - was:  # 刚空下来的城市，原来的可造列表已经过时
            sit.production_options.pop(cid, None)
        for c in sit.cities:
            if c.city_id in idle and c.city_id not in sit.production_options and not g.skip("list_city_production"):
                opts = await g.get("list_city_production", lambda c=c: game.list_city_production(c.city_id))
                if opts is not None:
                    sit.production_options[c.city_id] = opts
        if not lite:
            await _district_spots(g)
    if "units" in changed:
        if not any("SETTLER" in u.unit_type.upper() for u in sit.units):
            sit.settle_spots = []
        elif not lite and not sit.settle_spots:
            await _settle(g)
    return sit
