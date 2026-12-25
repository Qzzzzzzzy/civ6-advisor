"""新手小课堂：第一次遇到某个游戏概念时，用两三句话讲清楚它是什么、该怎么做。

每个概念只讲一次（记在 ~/.civ6-advisor/taught.json），每回合最多讲一个，
避免刷屏。可以在设置页关掉或者重新开始。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from civ6_advisor.game import Situation

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    text: str
    when: Callable[[Situation, list], bool]


def _units(sit: Situation, key: str) -> bool:
    return any(key in u.unit_type.upper() for u in sit.units)


def _found(findings: list, *words: str) -> bool:
    return any(any(w in f.title for w in words) for f in findings)


LESSONS: list[Lesson] = [
    Lesson("free_swap", "完成市政那回合，换政策卡免费",
           "平时换政策卡要花金币，但完成一个市政的那一回合可以随便换。"
           "养成习惯：每次完成市政，先打开政府界面看一眼。",
           lambda s, f: s.free_swap),
    Lesson("policy", "政策卡是什么",
           "推进市政会解锁政策卡，插进政府的槽位里生效。槽位分军事（红）、经济（黄）、外交（绿）和通配，"
           "卡要放进同色的槽。空槽随时可以免费插卡，别让它空着。",
           lambda s, f: bool(s.government and s.government.slots)),
    Lesson("eureka", "尤里卡和鼓舞：免费的一大截进度",
           "每个科技有一个「尤里卡」条件，每个市政有一个「鼓舞」条件，满足后这一项直接完成一大截。"
           "鼠标放在科技树上能看到条件，顺手能做到的就优先做。",
           lambda s, f: bool(s.tech and any(t.boosted or t.boost_desc for t in s.tech.available_techs))),
    Lesson("builder", "建造者：用次数换改良",
           "建造者默认有 3 次使用次数，每改良一格用一次，用完就消失。"
           "先改良奢侈品（每种奢侈品能给几座城加宜居度），再改加成资源和城市正在耕作的格子。",
           lambda s, f: _units(s, "BUILDER")),
    Lesson("settler", "开拓者和选城址",
           "建城需要开拓者，造开拓者会让城市人口 -1。好城址：靠河、湖或海岸（淡水给住房），周围有奢侈品和丘陵。"
           "两座城之间至少要隔 3 格。",
           lambda s, f: _units(s, "SETTLER")),
    Lesson("pantheon", "万神殿：先到先得",
           "攒够信仰（标准速度 25 点）就能选一条万神殿信条，整局有效。别的文明选过的你就不能再选，所以信仰够了就早点选。",
           lambda s, f: bool(s.pantheon and not s.pantheon.has_pantheon and s.overview.faith >= 15)),
    Lesson("governor", "总督：城市的长期加成",
           "完成特定市政会给总督头衔：可以任命一个新总督，或给已有的总督升级。"
           "总督派驻到城市后要几回合才生效，还会给这座城每回合 +8 忠诚度。",
           lambda s, f: bool(s.governors and s.governors.points_available > 0)),
    Lesson("envoy", "使者和城邦",
           "使者派给城邦能拿奖励：派 1、3、6 个时各有一档。在某个城邦的使者最多且至少 3 个，就成为它的宗主国，拿它独有的强力加成。",
           lambda s, f: bool(s.envoys and s.envoys.tokens_available > 0)),
    Lesson("district", "区域和相邻加成",
           "学院、圣地、商业中心这些区域要单独占一格，产出取决于周围地形和其他区域（相邻加成）。"
           "城市人口 1、4、7…时各多一个区域名额，所以区域要挑好位置、早点规划。",
           lambda s, f: any((c.currently_building or "").upper().startswith("DISTRICT_") for c in s.cities)
           or any(o.item_name.startswith("DISTRICT_") for opts in s.production_options.values() for o in opts)),
    Lesson("housing", "住房：人口的天花板",
           "人口接近住房上限时增长会明显变慢，超过就几乎不长。淡水、粮仓、水渠、农场都加住房。",
           lambda s, f: any(c.housing and c.population >= c.housing - 1 for c in s.cities)),
    Lesson("amenity", "宜居度：城市开不开心",
           "宜居度为负时城市减产，严重时出现叛军。改良奢侈品、娱乐区、部分政策卡和信条都能加宜居度。",
           lambda s, f: any(c.amenities <= 0 and c.population >= 3 for c in s.cities)),
    Lesson("loyalty", "忠诚度：城市会不会叛变",
           "附近别国的大城会拉低你城市的忠诚度，降到 0 城市会叛变。派总督（+8）最有效，提高宜居度、纪念碑也有用；光驻军没用，要配政策卡。",
           lambda s, f: any((c.loyalty_per_turn or 0) < 0 for c in s.cities)),
    Lesson("era", "时代分：黄金时代和黑暗时代",
           "完成「历史性时刻」（第一个建某区域、发现自然奇观、遇到新文明等）会得时代分。"
           "换时代时分数够高进入黄金时代（有奖励），太低是黑暗时代（城市忠诚度压力大）。超过门槛的分不会带到下个时代。",
           lambda s, f: s.overview.turn >= 20 and s.overview.era_score > 0),
    Lesson("discount", "区域打六折",
           "建成的专业区总数追上你解锁的区域种类后，数量偏少的那几种区域会便宜约 40%。"
           "区域一放下去价格就锁定，所以打折时先放好占位，之后再慢慢造。",
           lambda s, f: _found(f, "区域打折中", "就有区域能打折")),
    Lesson("chop", "砍树：一次性换生产力",
           "建造者可以移除树林和雨林，马上给城市一笔生产力，加到正在造的东西上。"
           "科技和市政越多，砍一次给得越多，用来赶开拓者、区域和奇观最划算。",
           lambda s, f: _found(f, "回合") and _found(f, "砍 ")),
    Lesson("dedication", "着力点：每个时代选一次",
           "换时代时要选一个着力点。黄金时代里它是强力加成，比如「雄伟壮丽」能用信仰买开拓者；"
           "普通和黑暗时代里它告诉你做什么能多拿时代分。",
           lambda s, f: _found(f, "着力点选")),
    Lesson("gold", "金币可以直接买东西",
           "城市生产界面可以用金币直接买单位和建筑（区域不能买），也能买地块。金币放着不会变多，攒够了就花。",
           lambda s, f: s.overview.gold >= 200),
    Lesson("trade", "商人和贸易路线",
           "商人能开贸易路线：国内路线给新城送粮食和生产力，国外路线给金币，路上还会自动修路。"
           "路线数量上限来自「对外贸易」市政、商业中心和港口。",
           lambda s, f: _units(s, "TRADER") or any("TRADER" in (c.currently_building or "").upper() for c in s.cities)),
    Lesson("great_people", "伟人：攒点数招募",
           "学院、工业区、商业中心等区域每回合给对应伟人点数，攒够就能招募；别的文明先攒够就会被抢走。"
           "点数不够时也能用金币或信仰「赞助」直接买，不想要的可以放弃、点数保留。",
           lambda s, f: bool(s.extras and any(g.cost and g.points >= 0.5 * g.cost for g in s.extras.great_people))),
    Lesson("lux_trade", "多余的奢侈品拿去换",
           "每种奢侈品一份能给最多 4 座城加宜居度，同一种多出来的不会再加。打开外交界面和 AI 交易，换它们的奢侈品或者每回合金币。"
           "交易一般 30 回合到期，到期前记得续签。",
           lambda s, f: _found(f, "多余的奢侈品")),
    Lesson("wonder", "奇观值不值得造",
           "奇观被别人抢先造好，投入的生产力基本拿不回来。前期城少时，开拓者和建造者通常比奇观划算；"
           "造之前在报告界面看看有没有别人在造。",
           lambda s, f: any((c.currently_building or "").upper().startswith("BUILDING_") and _found(f, "社区评价偏低")
                            for c in s.cities)),
    Lesson("defense", "敌人来了怎么守",
           "城市有自己的城防，造了古代城墙后城市能远程射击。把弓箭手放在城里或城边的丘陵上，近战单位挡在前面，受伤的单位撤回来回血。",
           lambda s, f: bool(s.threats)),
    Lesson("religion", "宗教：大预言家",
           "宗教名额有限，靠圣地攒大预言家点数，拿到大预言家后在圣地创立宗教。名额被抢光就创不了了，想走宗教要早做圣地。",
           lambda s, f: _units(s, "PROPHET") or bool(s.overview.religions_max and s.overview.turn >= 30
                                                     and not s.overview.our_religion and _found(f, "宗教"))),
]

BY_ID = {x.id: x for x in LESSONS}


class Classroom:
    """记录哪些概念已经讲过。path=None 时只在内存里。"""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.seen: set[str] = set()
        if path and path.exists():
            try:
                self.seen = set(json.loads(path.read_text(encoding="utf-8")).get("seen", []))
            except Exception as e:  # noqa: BLE001
                log.warning("读取小课堂记录失败: %s", e)

    @classmethod
    def default(cls) -> "Classroom":
        from civ6_advisor import steplog

        return cls(steplog.DIR / "taught.json")

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"seen": sorted(self.seen)}, ensure_ascii=False), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            log.warning("保存小课堂记录失败: %s", e)

    def next(self, sit: Situation, findings: list) -> Lesson | None:
        """这回合要讲的新概念（只返回，不标记）。"""
        for lesson in LESSONS:
            if lesson.id in self.seen:
                continue
            try:
                if lesson.when(sit, findings):
                    return lesson
            except Exception:  # noqa: BLE001
                continue
        return None

    def mark(self, lesson_id: str) -> None:
        self.seen.add(lesson_id)
        self._save()

    def reset(self) -> None:
        self.seen.clear()
        self._save()

    @property
    def progress(self) -> tuple[int, int]:
        return len(self.seen & set(BY_ID)), len(LESSONS)
