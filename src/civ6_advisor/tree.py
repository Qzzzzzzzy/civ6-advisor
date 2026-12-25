"""科技树和市政树：离某一项还差哪些、要多少回合、下一步先研究谁。

前置关系、花费、进度都从游戏里读，不同规则和模组也对得上。没读到时用下面的后备表，只拿来认路，
不拿来算回合。官方的科技树界面打开时用的就是这几个接口。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from civ6_advisor.queries import _END, _HEAD

T, C = "TECH_", "CIVIC_"

TREE_LUA = _HEAD + r"""
local function pre(rows, key, val)
  local out = {}
  for r in rows() do
    out[r[key]] = out[r[key]] or {}
    table.insert(out[r[key]], r[val])
  end
  return out
end
local tp, cp = pre(GameInfo.TechnologyPrereqs, "Technology", "PrereqTech"), pre(GameInfo.CivicPrereqs, "Civic", "PrereqCivic")
local function line(kind, cost, done, boosted, era, needs)
  print("NODE|" .. kind .. "|" .. math.floor(cost or 0) .. "|" .. math.floor(done or 0) .. "|" .. (boosted and 1 or 0)
        .. "|" .. (era or "") .. "|" .. table.concat(needs or {}, ","))
end
for t in GameInfo.Technologies() do
  local i, done = t.Index, 0
  pcall(function() done = te:GetResearchProgress(i) end)
  line(t.TechnologyType, te:GetResearchCost(i), done, te:HasBoostBeenTriggered(i), t.EraType, tp[t.TechnologyType])
end
for c in GameInfo.Civics() do
  local i, done = c.Index, 0
  pcall(function() done = cu:GetCulturalProgress(i) end)
  line(c.CivicType, cu:GetCultureCost(i), done, cu:HasBoostBeenTriggered(i), c.EraType, cp[c.CivicType])
end
""" + _END


@dataclass
class Node:
    type: str
    cost: int
    done: int  # 已经投入多少
    boosted: bool
    era: str
    needs: tuple[str, ...]

    @property
    def left(self) -> float:
        """还要多少点。没触发尤里卡的按三成机会触发估。"""
        rest = max(0, self.cost - self.done)
        return rest if self.boosted else max(0.0, rest - self.cost * 0.4 * 0.3)


@dataclass
class Path:
    """通往某一项（或几项）的路。"""

    target: str
    steps: list[str] = field(default_factory=list)  # 还没研究的，按能研究的先后排，最后一个是目标自己
    left: float = 0.0  # 一共还要多少点
    total: int = 0  # 这条路一共多少项
    guess: int = 0  # 未来时代的前置每局随机，游戏不给看：按这么多项估，已经算进 left 和 total

    @property
    def have(self) -> int:
        return self.total - self.missing

    @property
    def missing(self) -> int:
        return len(self.steps) + self.guess


GUESS = 3  # 未来时代的一项，除了看得见的前置，大约还要先研究几项


class Tree:
    def __init__(self, nodes: dict[str, Node], real: bool = True):
        self.nodes = nodes
        self.real = real  # 从游戏里读的；False = 后备表，花费只是参考
        self._up: dict[str, frozenset[str]] = {}

    def __bool__(self) -> bool:
        return bool(self.nodes)

    def upstream(self, target: str) -> frozenset[str]:
        """要研究到它，一共要哪些（含它自己）。"""
        if target in self._up:
            return self._up[target]
        seen, todo = set(), [target]
        while todo:
            t = todo.pop()
            if t in seen or t not in self.nodes:
                continue
            seen.add(t)
            todo += self.nodes[t].needs
        self._up[target] = frozenset(seen)
        return self._up[target]

    def path(self, target: str, have: set[str], ready: frozenset[str] | set[str] = frozenset()) -> Path | None:
        """已经有 have 时，去 target 还差哪些。ready 是现在就能研究的。目标不在这个版本里返回 None。"""
        return self.paths((target,), have, ready)

    def paths(self, targets, have: set[str], ready: frozenset[str] | set[str] = frozenset()) -> Path | None:
        """同时要几项时，合起来还差哪些（共同的前置只算一次）。"""
        targets = [t for t in targets if t in self.nodes]
        if not targets:
            return None
        need = frozenset().union(*(self.upstream(t) for t in targets))
        hidden = [t for t in targets if not self.nodes[t].needs and self.nodes[t].era == "ERA_FUTURE" and t not in have and t not in ready]
        left = {t for t in need if t not in have}
        steps: list[str] = []
        while left:  # 前置齐了的先排，便宜的在前；前置看不见的放最后
            ok = [t for t in left if not any(p in left for p in self.nodes[t].needs)] or list(left)
            t = min(ok, key=lambda t: (t in hidden, self.nodes[t].left, t))
            steps.append(t)
            left.discard(t)
        guess = GUESS if hidden else 0
        cost = sum(self.nodes[t].left for t in steps) + guess * max((self.nodes[t].cost for t in hidden), default=0)
        return Path(targets[-1], steps, cost, len(need) + guess, guess)


def far_from_future(tree: Tree, have: set[str], pre: str = T) -> bool:
    """离未来时代还远：信息时代和更早的还有一大把没研究。"""
    return sum(1 for t, n in tree.nodes.items() if t.startswith(pre) and n.era != "ERA_FUTURE" and t not in have) > 8


def parse_tree(lines: list[str]) -> Tree:
    nodes = {}
    for ln in lines:
        p = ln.split("|")
        if p[0] != "NODE" or len(p) < 7:
            continue
        try:
            nodes[p[1]] = Node(p[1], int(p[2]), int(p[3]), p[4] == "1", p[5], tuple(x for x in p[6].split(",") if x))
        except ValueError:
            continue
    return Tree(nodes)


# ------------------------------------------------------------------ 后备表（风云变幻，标准速度）

_TECHS = """
ANCIENT POTTERY 25; ANCIENT ANIMAL_HUSBANDRY 25; ANCIENT MINING 25; ANCIENT SAILING 50; ANCIENT ASTROLOGY 50
ANCIENT IRRIGATION 50 POTTERY; ANCIENT WRITING 50 POTTERY; ANCIENT ARCHERY 50 ANIMAL_HUSBANDRY; ANCIENT MASONRY 80 MINING
ANCIENT BRONZE_WORKING 80 MINING; ANCIENT THE_WHEEL 80 MINING
CLASSICAL CELESTIAL_NAVIGATION 120 SAILING ASTROLOGY; CLASSICAL CURRENCY 120 WRITING; CLASSICAL HORSEBACK_RIDING 120 ARCHERY
CLASSICAL IRON_WORKING 120 BRONZE_WORKING; CLASSICAL SHIPBUILDING 200 SAILING; CLASSICAL MATHEMATICS 200 CURRENCY
CLASSICAL CONSTRUCTION 200 MASONRY HORSEBACK_RIDING; CLASSICAL ENGINEERING 200 THE_WHEEL
MEDIEVAL BUTTRESS 300 SHIPBUILDING MATHEMATICS; MEDIEVAL MILITARY_TACTICS 300 MATHEMATICS; MEDIEVAL APPRENTICESHIP 300 CURRENCY HORSEBACK_RIDING
MEDIEVAL MACHINERY 300 IRON_WORKING ENGINEERING; MEDIEVAL STIRRUPS 390 HORSEBACK_RIDING; MEDIEVAL EDUCATION 390 APPRENTICESHIP MATHEMATICS
MEDIEVAL MILITARY_ENGINEERING 390 CONSTRUCTION; MEDIEVAL CASTLES 390 CONSTRUCTION
RENAISSANCE CARTOGRAPHY 600 SHIPBUILDING; RENAISSANCE MASS_PRODUCTION 600 EDUCATION SHIPBUILDING; RENAISSANCE BANKING 600 EDUCATION STIRRUPS
RENAISSANCE GUNPOWDER 600 STIRRUPS MILITARY_ENGINEERING; RENAISSANCE PRINTING 600 MACHINERY; RENAISSANCE SQUARE_RIGGING 730 CARTOGRAPHY
RENAISSANCE ASTRONOMY 730 EDUCATION; RENAISSANCE METAL_CASTING 730 GUNPOWDER; RENAISSANCE SIEGE_TACTICS 730 CASTLES
INDUSTRIAL INDUSTRIALIZATION 930 MASS_PRODUCTION SQUARE_RIGGING; INDUSTRIAL SCIENTIFIC_THEORY 930 ASTRONOMY BANKING
INDUSTRIAL BALLISTICS 930 METAL_CASTING; INDUSTRIAL MILITARY_SCIENCE 930 PRINTING SIEGE_TACTICS; INDUSTRIAL STEAM_POWER 1070 INDUSTRIALIZATION
INDUSTRIAL SANITATION 1070 SCIENTIFIC_THEORY; INDUSTRIAL ECONOMICS 1070 METAL_CASTING SCIENTIFIC_THEORY; INDUSTRIAL RIFLING 1070 BALLISTICS MILITARY_SCIENCE
MODERN FLIGHT 1250 INDUSTRIALIZATION SCIENTIFIC_THEORY; MODERN REPLACEABLE_PARTS 1250 ECONOMICS; MODERN STEEL 1250 RIFLING; MODERN REFINING 1250 RIFLING
MODERN ELECTRICITY 1370 STEAM_POWER; MODERN RADIO 1370 FLIGHT STEAM_POWER; MODERN CHEMISTRY 1370 SANITATION; MODERN COMBUSTION 1370 STEEL RIFLING
ATOMIC ADVANCED_FLIGHT 1480 RADIO; ATOMIC ROCKETRY 1480 RADIO CHEMISTRY; ATOMIC ADVANCED_BALLISTICS 1480 REPLACEABLE_PARTS STEEL
ATOMIC COMBINED_ARMS 1480 STEEL COMBUSTION; ATOMIC PLASTICS 1480 COMBUSTION; ATOMIC COMPUTERS 1660 ELECTRICITY RADIO
ATOMIC NUCLEAR_FISSION 1660 COMBINED_ARMS ADVANCED_BALLISTICS; ATOMIC SYNTHETIC_MATERIALS 1660 PLASTICS
INFORMATION TELECOMMUNICATIONS 1850 COMPUTERS; INFORMATION SATELLITES 1850 ADVANCED_FLIGHT ROCKETRY; INFORMATION GUIDANCE_SYSTEMS 1850 ROCKETRY ADVANCED_BALLISTICS
INFORMATION LASERS 1850 NUCLEAR_FISSION; INFORMATION COMPOSITES 1850 SYNTHETIC_MATERIALS; INFORMATION STEALTH_TECHNOLOGY 1850 SYNTHETIC_MATERIALS
INFORMATION ROBOTICS 2155 COMPUTERS; INFORMATION NUCLEAR_FUSION 2155 LASERS; INFORMATION NANOTECHNOLOGY 2155 COMPOSITES
FUTURE SMART_MATERIALS 2200; FUTURE ADVANCED_AI 2200; FUTURE ADVANCED_POWER_CELLS 2200; FUTURE CYBERNETICS 2200; FUTURE PREDICTIVE_SYSTEMS 2200
FUTURE SEASTEADS 2200; FUTURE OFFWORLD_MISSION 2500
"""
_CIVICS = """
ANCIENT CODE_OF_LAWS 20; ANCIENT CRAFTSMANSHIP 40 CODE_OF_LAWS; ANCIENT FOREIGN_TRADE 40 CODE_OF_LAWS; ANCIENT MILITARY_TRADITION 50 CRAFTSMANSHIP
ANCIENT STATE_WORKFORCE 70 CRAFTSMANSHIP; ANCIENT EARLY_EMPIRE 70 FOREIGN_TRADE; ANCIENT MYSTICISM 50 FOREIGN_TRADE
CLASSICAL GAMES_RECREATION 110 STATE_WORKFORCE; CLASSICAL POLITICAL_PHILOSOPHY 110 STATE_WORKFORCE EARLY_EMPIRE; CLASSICAL DRAMA_POETRY 110 EARLY_EMPIRE
CLASSICAL MILITARY_TRAINING 120 MILITARY_TRADITION GAMES_RECREATION; CLASSICAL DEFENSIVE_TACTICS 175 GAMES_RECREATION POLITICAL_PHILOSOPHY
CLASSICAL RECORDED_HISTORY 175 POLITICAL_PHILOSOPHY DRAMA_POETRY; CLASSICAL THEOLOGY 120 DRAMA_POETRY MYSTICISM
MEDIEVAL NAVAL_TRADITION 200 DEFENSIVE_TACTICS; MEDIEVAL FEUDALISM 275 DEFENSIVE_TACTICS; MEDIEVAL CIVIL_SERVICE 275 DEFENSIVE_TACTICS RECORDED_HISTORY
MEDIEVAL MERCENARIES 290 MILITARY_TRAINING FEUDALISM; MEDIEVAL MEDIEVAL_FAIRES 385 FEUDALISM; MEDIEVAL GUILDS 385 FEUDALISM CIVIL_SERVICE
MEDIEVAL DIVINE_RIGHT 290 CIVIL_SERVICE THEOLOGY
RENAISSANCE EXPLORATION 400 MERCENARIES MEDIEVAL_FAIRES; RENAISSANCE HUMANISM 540 MEDIEVAL_FAIRES GUILDS; RENAISSANCE DIPLOMATIC_SERVICE 540 GUILDS
RENAISSANCE REFORMED_CHURCH 400 DIVINE_RIGHT; RENAISSANCE MERCANTILISM 655 HUMANISM; RENAISSANCE THE_ENLIGHTENMENT 655 DIPLOMATIC_SERVICE
INDUSTRIAL COLONIALISM 725 MERCANTILISM; INDUSTRIAL CIVIL_ENGINEERING 920 MERCANTILISM; INDUSTRIAL NATIONALISM 920 THE_ENLIGHTENMENT
INDUSTRIAL OPERA_BALLET 725 THE_ENLIGHTENMENT; INDUSTRIAL NATURAL_HISTORY 870 COLONIALISM; INDUSTRIAL URBANIZATION 1060 CIVIL_ENGINEERING NATIONALISM
INDUSTRIAL SCORCHED_EARTH 1060 NATIONALISM
MODERN CONSERVATION 1255 NATURAL_HISTORY URBANIZATION; MODERN MASS_MEDIA 1410 URBANIZATION; MODERN MOBILIZATION 1410 URBANIZATION; MODERN CAPITALISM 1560 MASS_MEDIA
MODERN IDEOLOGY 660 MASS_MEDIA MOBILIZATION; MODERN SUFFRAGE 1715 IDEOLOGY; MODERN TOTALITARIANISM 1715 IDEOLOGY; MODERN CLASS_STRUGGLE 1715 IDEOLOGY
ATOMIC CULTURAL_HERITAGE 1955 CONSERVATION; ATOMIC COLD_WAR 2185 IDEOLOGY; ATOMIC PROFESSIONAL_SPORTS 2185 IDEOLOGY
ATOMIC RAPID_DEPLOYMENT 2415 COLD_WAR; ATOMIC SPACE_RACE 2415 COLD_WAR
INFORMATION ENVIRONMENTALISM 2880 CULTURAL_HERITAGE RAPID_DEPLOYMENT; INFORMATION GLOBALIZATION 2880 RAPID_DEPLOYMENT SPACE_RACE
INFORMATION SOCIAL_MEDIA 2880 PROFESSIONAL_SPORTS SPACE_RACE
FUTURE OPTIMIZATION_IMPERATIVE 3200; FUTURE DISTRIBUTED_SOVEREIGNTY 3200; FUTURE GLOBAL_WARMING_MITIGATION 3200
"""


def _table(text: str, pre: str) -> dict[str, Node]:
    out = {}
    for item in text.replace("\n", ";").split(";"):
        w = item.split()
        if len(w) >= 3:
            out[pre + w[1]] = Node(pre + w[1], int(w[2]), 0, False, "ERA_" + w[0], tuple(pre + x for x in w[3:]))
    return out


FALLBACK = Tree(_table(_TECHS, T) | _table(_CIVICS, C), real=False)


def of(sit) -> Tree:
    """这一局的科技树；没读到就用后备表（real=False）。"""
    t = getattr(sit, "tree", None)
    return t if t else FALLBACK
