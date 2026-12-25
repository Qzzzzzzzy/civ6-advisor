"""新手失误跟踪 + 本局复盘。

规则引擎（rules/）只看"这一刻"的局势；有些新手失误要跨回合比较才看得出来：
- 完成市政那回合可以免费换政策卡，过了就要花金币；
- 建造者好几回合原地不动；
- 金币、总督头衔、使者攒着不用；
- 城市一直顶着住房上限、宜居度为负；
- 城市丢了（叛变或被占）。

Tracker 每回合看一次局势，记录这些情况，必要时给出提醒（Finding），
并累计成"本局复盘"。它还记着这局选的胜利路线、每回合的产出（算进度快慢用）。
数据按局保存在 ~/.civ6-advisor/games/current.json，换了一局会把旧的归档；读回同一局的旧存档不算换局。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from civ6_advisor import pace, route
from civ6_advisor.game import Situation
from civ6_advisor.geo import Plot, hex_distance
from civ6_advisor.rules.base import Finding, Priority

log = logging.getLogger(__name__)

# 连续多少回合才算"闲置/囤积"（太短会误报：比如建造者在等边界扩张）
BUILDER_IDLE = 2
GOLD_HOARD = 5
GOVERNOR_IDLE = 3
ENVOY_IDLE = 3
HOUSING_CAP = 5
PANTHEON_LATE = 3


@dataclass(frozen=True)
class Mistake:
    key: str
    label: str  # 复盘里的名字
    unit: str  # 计数单位
    weight: float  # 每次的"代价"，用来给复盘排序
    tip: str  # 怎么避免


MISTAKES = {m.key: m for m in [
    Mistake("missed_swap", "完成市政那回合没换政策卡", "次", 6,
            "每次完成市政，先打开政府界面看一眼：那一回合换卡不花钱。军师会在那回合标「本回合免费」。"),
    Mistake("idle_builder", "建造者原地闲置", "个·回合", 1.5,
            "建造者每回合都该在去改良的路上。先改奢侈品（加宜居度），再改加成资源和城市正在用的格子。"),
    Mistake("gold_hoard", "金币囤着没花", "回合", 1.2,
            "金币不会生利息。买开拓者、建造者、建筑或者地块，比放着强；留 100 左右应急就够。"),
    Mistake("governor_idle", "总督头衔攒着没用", "回合", 1.5,
            "拿到总督头衔就任命或升级，总督上任要几回合才生效，越早越好。"),
    Mistake("envoy_idle", "使者攒着没派", "回合", 0.8,
            "使者派出去才有奖励。优先凑满 3 个拿宗主国，或者投给对你最有用的城邦类型。"),
    Mistake("empty_slot", "政策槽空着", "回合", 2,
            "空槽可以随时免费插卡，哪怕卡作用不大也比空着好。"),
    Mistake("housing_cap", "城市顶着住房上限", "城·回合", 0.4,
            "人口到住房上限后增长会大幅变慢。靠河/湖建城，造粮仓、水渠，改良农场。"),
    Mistake("amenity_neg", "城市宜居度为负", "城·回合", 0.6,
            "宜居度为负会减产，严重时出现叛军。改良奢侈品、造娱乐区或者插相关政策卡。"),
    Mistake("pantheon_late", "信仰够了却没选万神殿", "回合", 1.5,
            "万神殿先到先得，信仰够了就选，好的信条会被别的文明抢走。"),
    Mistake("lost_city", "丢了城市", "座", 15,
            "城市忠诚度为负时要尽快处理（派总督、造纪念碑、提高宜居度）；边境城市要有城墙和守军。"),
]}


def _home() -> Path:
    from civ6_advisor import steplog

    return steplog.DIR


def _policies(sit: Situation) -> list:
    g = sit.government
    return [s.current_policy for s in g.slots] if g else []


def _builders(sit: Situation) -> list:
    return [u for u in sit.units if u.build_charges > 0 and "BUILDER" in u.unit_type.upper()]


def _short(text: str, n: int = 14) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class Tracker:
    """一局游戏的失误跟踪。path=None 时只在内存里（演示模式、测试）。"""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.data = self._fresh()
        self._findings: list[Finding] = []
        if path and path.exists():
            try:
                self.data = {**self._fresh(), **json.loads(path.read_text(encoding="utf-8"))}
            except Exception as e:  # noqa: BLE001
                log.warning("读取复盘数据失败，重新开始: %s", e)

    @classmethod
    def default(cls) -> "Tracker":
        return cls(_home() / "games" / "current.json")

    @staticmethod
    def _fresh() -> dict:
        return {
            "civ": "", "leader": "", "start_turn": None, "last_turn": None, "turns_seen": 0,
            "counts": {}, "examples": {}, "chances": {}, "streaks": {}, "prev": {},
            "cities_founded": 0, "eras": [], "started_at": time.time(),
            "seed": "", "log": [], "route": "", "route_by": "",
        }

    # ---------------- 存取

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            log.warning("保存复盘数据失败: %s", e)

    def _archive(self) -> None:
        if not self.path or not self.path.exists() or not self.data.get("turns_seen"):
            return
        stamp = time.strftime("%Y%m%d-%H%M", time.localtime(self.data.get("started_at") or time.time()))
        name = f"{self.data.get('civ') or 'game'}-{stamp}.json".replace("/", "_")
        try:
            self.path.replace(self.path.with_name(name))
        except Exception as e:  # noqa: BLE001
            log.warning("归档上一局失败: %s", e)

    def _add(self, key: str, n: float = 1, example: str = "") -> None:
        c = self.data["counts"]
        c[key] = c.get(key, 0) + n
        if example:
            ex = self.data["examples"].setdefault(key, [])
            if example not in ex and len(ex) < 4:
                ex.append(example)

    def _chance(self, key: str) -> None:
        self.data["chances"][key] = self.data["chances"].get(key, 0) + 1

    def _streak(self, key: str, on: bool) -> int:
        s = self.data["streaks"]
        s[key] = s.get(key, 0) + 1 if on else 0
        return s[key]

    # ---------------- 胜利路线、每回合产出

    def history(self) -> list[pace.Snap]:
        out = []
        for row in self.data["log"]:
            try:
                out.append(pace.Snap(*row))
            except TypeError:  # 别的版本存的，列数对不上
                continue
        return out

    def route(self, sit: Situation) -> str:
        """这局走哪条胜利路线。玩家选过就听玩家的；没选过先用推荐的，前 50 回合之后不再自己变。"""
        d = self.data
        if d["route_by"] != "player" and not (d["route"] and pace.std_turn(sit) > 50 and route.possible(sit, d["route"])):
            d["route"], d["route_by"] = route.recommend(sit), "auto"
        return d["route"]

    def set_route(self, kind: str | None) -> None:
        """玩家自己选的；None = 改回推荐的。"""
        self.data["route"], self.data["route_by"] = kind or "", "player" if kind else ""
        self._save()

    # ---------------- 每回合

    def observe(self, sit: Situation) -> list[Finding]:
        """看一次局势：更新统计，返回需要额外提醒的 Finding；同一回合重复调用只返回上次的结果。

        顺便把这局的路线和历史产出放进局势里，后面的规则要用。
        """
        turn = sit.overview.turn
        civ = sit.civ.civ_type if sit.civ else sit.overview.civ_name
        d = self.data
        if d["last_turn"] is not None:
            same = civ == d["civ"] and (sit.seed == d["seed"] if sit.seed and d["seed"] else turn >= d["last_turn"])
            if not same:
                self._archive()  # 换了一局
                self.data = d = self._fresh()
            elif turn < d["last_turn"]:  # 读了同一局的旧存档：后来发生的不算
                d["log"] = [r for r in d["log"] if r[0] < turn]
                d["eras"] = [e for e in d["eras"] if e["turn"] <= turn]
                d["streaks"], d["prev"], d["last_turn"] = {}, {}, None
        d["seed"] = sit.seed or d["seed"]
        if not d["log"] or d["log"][-1][0] < turn:
            d["log"].append(list(pace.snap(sit)))
        sit.route, sit.history = self.route(sit), self.history()
        sit.route_auto = self.data["route_by"] != "player"
        if d["last_turn"] == turn:
            sit.free_swap = bool(d["prev"].get("free_swap"))
            return [f for f in self._findings if f.still is None or f.still(sit)]  # 这回合里已经处理掉的不再提

        d["civ"] = civ
        d["civ_name"] = sit.civ.civ_name if sit.civ else sit.overview.civ_name
        d["leader"] = sit.civ.leader_type if sit.civ else sit.overview.leader_name
        if d["start_turn"] is None:
            d["start_turn"] = turn
        first = d["last_turn"] is None
        consecutive = not first and turn == d["last_turn"] + 1
        prev = d["prev"] if consecutive else {}
        d["last_turn"] = turn
        d["turns_seen"] += 1

        out: list[Finding] = []
        try:
            out += self._civics(sit, prev)
            out += self._builders(sit, prev)
            out += self._hoards(sit)
            self._cities(sit, prev)
            self._era(sit)
        except Exception as e:  # noqa: BLE001  跟踪出错不能影响主流程
            log.warning("失误跟踪出错: %s", e, exc_info=True)
        self._findings = out
        self._save()
        return list(out)

    def _civics(self, sit: Situation, prev: dict) -> list[Finding]:
        d = self.data
        civics = sit.tech.completed_civic_count if sit.tech else None
        policies = _policies(sit)
        # 上回合是免费换卡机会、也有更好的卡可换，这回合卡组却完全没变 → 错过
        if prev.get("free_swap") and prev.get("swaps") and policies and policies == prev.get("policies"):
            self._add("missed_swap", 1, f"第 {d['last_turn'] - 1} 回合")
        free = bool(prev) and civics is not None and prev.get("civics") is not None and civics > prev["civics"]
        sit.free_swap = free
        swaps = 0
        if free:
            self._chance("free_swap")
            try:
                from civ6_advisor.rules.decisions import plan_policies

                swaps = sum(1 for x in plan_policies(sit)
                            if x["current"] and x["best"] and x["best"].policy_type != x["current"])
            except Exception:  # noqa: BLE001
                swaps = 0
        d["prev"].update({"civics": civics, "policies": policies, "free_swap": free, "swaps": swaps})

        try:
            from civ6_advisor.rules.empire import fillable_slots

            empty = bool(sit.government and fillable_slots(sit.government))
        except Exception:  # noqa: BLE001
            empty = False
        if self._streak("empty_slot", empty) >= 2:
            self._add("empty_slot")
        return []

    def _builders(self, sit: Situation, prev: dict) -> list[Finding]:
        out: list[Finding] = []
        now = {str(u.unit_id): [u.x, u.y, u.build_charges] for u in _builders(sit)}
        before = prev.get("builders") or {}
        idle = self.data["prev"].get("builder_idle") or {}
        new_idle = {}
        for uid, pos in now.items():
            new_idle[uid] = idle.get(uid, 0) + 1 if before.get(uid) == pos else 0
        self.data["prev"].update({"builders": now, "builder_idle": new_idle})
        lazy = [(u, new_idle[str(u.unit_id)]) for u in _builders(sit) if new_idle.get(str(u.unit_id), 0) >= BUILDER_IDLE]
        for u, n in lazy:
            self._add("idle_builder", 1)
        if lazy:
            u, n = max(lazy, key=lambda x: x[1])
            plots = [Plot(u.x, u.y, "unit", "闲着的建造者")]
            action = "让它去改良格子；实在没活干可以先放着等新资源/新城。"
            spots = (sit.facts.improvable_now if sit.facts is not None else [])
            if spots:
                r = min(spots, key=lambda r: hex_distance(u.x, u.y, r.x, r.y))
                from civ6_advisor.names import resource_cn

                plots.append(Plot(r.x, r.y, "improve", resource_cn(r.resource)))
                action = f"最近的活：{r.city}附近的{resource_cn(r.resource)}（{r.x},{r.y}），离它 {hex_distance(u.x, u.y, r.x, r.y)} 格。"
            more = f"（共 {len(lazy)} 个）" if len(lazy) > 1 else ""
            out.append(Finding(Priority.MEDIUM, "单位", f"建造者在原地闲了 {n} 回合{more}",
                               f"它在 ({u.x},{u.y})，还剩 {u.build_charges} 次。闲着的建造者每回合都在浪费。",
                               action, plots=plots, tag="coach",
                               still=lambda s, at=(u.x, u.y, u.build_charges): any((b.x, b.y, b.build_charges) == at for b in _builders(s))))
        return out

    def _hoards(self, sit: Situation) -> list[Finding]:
        out: list[Finding] = []
        o, d = sit.overview, self.data
        mult = (o.speed_cost_multiplier or 100) / 100
        # 金币：明显超出需要、而且还在涨
        threshold = max(250, o.turn * 5) * mult
        rising = o.gold >= (d["prev"].get("gold") or 0) - 5
        n = self._streak("gold_hoard", o.gold >= threshold and rising)
        d["prev"]["gold"] = o.gold
        if n >= GOLD_HOARD:
            self._add("gold_hoard")
            action = "买开拓者/建造者/建筑，或者买地块。"
            try:
                from civ6_advisor.names import production_cn
                from civ6_advisor.rules.decisions import buy_plan

                plan = buy_plan(sit)
                if plan:
                    action = "可以买：" + "；".join(
                        f"{city.name} 买{production_cn(opt.item_name)}（{opt.gold_cost} 金）"
                        for _v, opt, city, _w, _b in plan) + "。"
            except Exception:  # noqa: BLE001
                pass
            out.append(Finding(Priority.MEDIUM, "经济", f"金币已经囤了 {n} 回合（{o.gold:.0f}）",
                               "金币放着不会变多，早花早见效。留一百多应急就够。", action, tag="coach",
                               still=lambda s: s.overview.gold >= threshold))
        # 总督头衔
        g = sit.governors
        n = self._streak("governor_idle", bool(g and g.points_available > 0))
        if n >= GOVERNOR_IDLE:
            self._add("governor_idle")
            out.append(Finding(Priority.HIGH, "城市", f"总督头衔已经放了 {n} 回合",
                               "头衔不用就是白白浪费，总督上任还要几回合才生效。",
                               "打开总督界面任命或升级（具体选谁看上面的「总督」建议）。", tag="coach",
                               still=lambda s: bool(s.governors and s.governors.points_available > 0)))
        # 使者
        e = sit.envoys
        n = self._streak("envoy_idle", bool(e and e.tokens_available > 0))
        if n >= ENVOY_IDLE:
            self._add("envoy_idle")
            out.append(Finding(Priority.MEDIUM, "外交", f"{e.tokens_available} 个使者放了 {n} 回合没派",
                               "使者派出去才有奖励。", "打开城邦界面派出去（看上面的「使者」建议）。", tag="coach",
                               still=lambda s: bool(s.envoys and s.envoys.tokens_available > 0)))
        # 万神殿
        p = sit.pantheon
        cost = sit.pantheon_cost
        can = bool(p and not p.has_pantheon and p.available_beliefs and p.faith_balance >= cost)
        if can:
            if self.data["streaks"].get("pantheon_late", 0) == 0:
                self._chance("pantheon")
        n = self._streak("pantheon_late", can)
        if n >= PANTHEON_LATE:
            self._add("pantheon_late")
        return out

    def _cities(self, sit: Situation, prev: dict) -> None:
        d = self.data
        now = {str(c.city_id): {"name": c.name, "loy": c.loyalty_per_turn} for c in sit.cities}
        before = prev.get("cities")
        if before is not None:
            for cid, info in before.items():
                if cid not in now:
                    how = "忠诚度归零叛变" if (info.get("loy") or 0) < 0 else "被占领或失去"
                    self._add("lost_city", 1, f"{info['name']}（第 {d['last_turn']} 回合，{how}）")
            d["cities_founded"] += sum(1 for cid in now if cid not in before)
        d["prev"]["cities"] = now
        for c in sit.cities:
            if c.housing and c.population >= c.housing:
                self._add("housing_cap", 1, c.name)
            if c.amenities < 0:
                self._add("amenity_neg", 1, c.name)

    def _era(self, sit: Situation) -> None:
        o = sit.overview
        eras = self.data["eras"]
        if o.era_name and (not eras or eras[-1]["era"] != o.era_name):
            eras.append({"era": o.era_name, "turn": o.turn})

    # ---------------- 复盘

    def last_game(self) -> list[pace.Snap]:
        """上一局的产出记录，玩了三十回合以上的才算。"""
        if not self.path or not self.path.parent.is_dir():
            return []
        old = sorted((p for p in self.path.parent.glob("*.json") if p != self.path), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in old[:5]:
            try:
                rows = [pace.Snap(*r) for r in json.loads(p.read_text(encoding="utf-8")).get("log", [])]
            except (OSError, ValueError, TypeError):
                continue
            if len(rows) >= 30:
                return rows
        return []

    def _rhythm(self, sit: Situation) -> list[str]:
        """每 25 回合的科技、文化、城市数，和参考线、上一局比。"""
        hist, prev, k, out = self.history(), self.last_game(), pace.speed(sit), []

        def near(rows, t):
            s = min(rows, key=lambda s: abs(s.turn - t), default=None)
            return s if s is not None and abs(s.turn - t) <= 2 else None

        for c in range(25, 500, 25):
            s = near(hist, round(c * k))
            if s is None:
                continue
            row = (f"· 第 {s.turn} 回合：科技 {s.sci:.0f}（一般 {pace.line('sci', c):.0f}），文化 {s.cul:.0f}（一般 {pace.line('cul', c):.0f}），"
                   f"{s.cities} 座城（一般 {pace.line('cities', c):.0f}）")
            p = near(prev, round(c * k))
            out.append(row + (f"；上一局这时候是 {p.sci:.0f}、{p.cul:.0f}、{p.cities}" if p else ""))
        return out

    def review(self, sit: Situation | None = None) -> str:
        d = self.data
        if not d.get("turns_seen"):
            return "还没有记录到这局的数据。军师连上游戏、过几个回合后再来看复盘。"
        lines = [f"本局复盘（{d.get('civ_name') or d.get('civ') or ''}，第 {d['start_turn']}–{d['last_turn']} 回合，军师看了 {d['turns_seen']} 个回合）", ""]
        counts = d["counts"]
        ranked = sorted((k for k, v in counts.items() if v and k in MISTAKES),
                        key=lambda k: -counts[k] * MISTAKES[k].weight)
        if ranked:
            lines.append("最值得改进的地方（按影响大小排）：")
            for i, k in enumerate(ranked[:5], 1):
                m = MISTAKES[k]
                ex = d["examples"].get(k) or []
                exs = f"（{'、'.join(_short(x, 18) for x in ex[:3])}）" if ex and k in ("missed_swap", "lost_city") else ""
                if k in ("housing_cap", "amenity_neg") and ex:
                    exs = f"（主要是 {'、'.join(ex[:3])}）"
                lines.append(f"{i}. {m.label}：{counts[k]:.0f} {m.unit}{exs}")
                lines.append(f"   下次：{m.tip}")
            lines.append("")
        good = []
        ch = d["chances"]
        if ch.get("free_swap"):
            missed = counts.get("missed_swap", 0)
            good.append(f"免费换卡机会 {ch['free_swap']} 次，错过 {missed:.0f} 次" + ("，很好" if not missed else ""))
        if ch.get("pantheon") and not counts.get("pantheon_late") and sit is not None and sit.pantheon and sit.pantheon.has_pantheon:
            good.append("信仰一够就选了万神殿")
        if d["turns_seen"] >= 10 and not counts.get("idle_builder"):
            good.append("建造者一直在干活")
        if d["turns_seen"] >= 10 and not counts.get("gold_hoard"):
            good.append("金币没有乱囤")
        if d.get("cities_founded"):
            good.append(f"这期间新建/获得 {d['cities_founded']} 座城")
        if sit is not None:
            good.append(f"现在 {len(sit.cities)} 座城，总人口 {sit.overview.total_population}")
            if sit.route:
                v = route.view(sit)
                good.append(f"{v.route.kind}路线走到{v.step}「{v.stage.name}」")
        if good:
            lines.append("做得不错 / 现状：")
            lines += [f"· {g}" for g in good]
            lines.append("")
        if sit is not None and (rows := self._rhythm(sit)):
            lines += ["这局的节奏：", *rows, ""]
        if len(d["eras"]) > 1:
            lines.append("时代：" + " → ".join(f"{e['era']}(第{e['turn']}回合)" for e in d["eras"]))
            lines.append("")
        if not ranked:
            lines.append("目前没发现明显的新手失误，继续保持。")
        lines.append("说明：复盘只统计军师能看出来的几类失误，不代表这局打得好不好；欢迎在 GitHub 提意见。")
        return "\n".join(lines)
