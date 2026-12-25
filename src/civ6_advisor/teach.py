"""新手小课堂：第一次遇到某个游戏概念时，用两三句话讲清楚它是什么、该怎么做。

每个概念只讲一次（记在 ~/.civ6-advisor/taught.json），每回合最多讲一个，
避免刷屏。想细看的点「详细看」，跳到「百科」里对应的那篇。可以在设置页关掉或者重新开始。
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
    more: str = ""  # 百科里讲得更细的那篇（标题）


def _units(sit: Situation, key: str) -> bool:
    return any(key in u.unit_type.upper() for u in sit.units)


def _found(findings: list, *words: str) -> bool:
    return any(any(w in f.title for w in words) for f in findings)


def _knows(sit: Situation, *types: str) -> bool:
    """研究出了其中一项。"""
    return bool(sit.facts and (sit.facts.techs | sit.facts.civics) & set(types))


def _built(sit: Situation, *names: str) -> bool:
    return any(any(n in b.upper() for n in names) for c in sit.cities for b in c.buildings or [])


def _state(sit: Situation, *keys: str) -> bool:
    """有哪个文明和我是这种关系。"""
    return any(c.has_met and any(k in (c.diplomatic_state or "").upper() for k in keys) for c in sit.diplomacy)


def _std(sit: Situation) -> float:
    from civ6_advisor import pace

    return pace.std_turn(sit)


LESSONS: list[Lesson] = [
    Lesson("turn", "一个回合做什么",
           "先看有没有敌人，再选科技和市政，给空闲的城市选要造的东西，最后动单位。右下角的大按钮会提醒还差什么，它变成「下一回合」就能按了。",
           lambda s, f: s.overview.turn <= 12, more="一个回合按什么顺序做"),
    Lesson("yields", "那些数字和图标",
           "粮食长人口，生产力造东西，金币买东西，科技和文化各推一棵树，信仰先留着选万神殿。前 100 回合最要紧的是多建几座城。",
           lambda s, f: 2 <= s.overview.turn <= 15, more="这个游戏在玩什么"),
    Lesson("free_swap", "完成市政那回合，换政策卡免费",
           "平时换政策卡要花金币，但完成一个市政的那一回合可以随便换。"
           "养成习惯：每次完成市政，先打开政府界面看一眼。",
           lambda s, f: s.free_swap, more="政策卡怎么选"),
    Lesson("policy", "政策卡是什么",
           "推进市政会解锁政策卡，插进政府的槽位里生效。槽位分军事（红）、经济（黄）、外交（绿）和通配，"
           "卡要放进同色的槽。空槽随时可以免费插卡，别让它空着。",
           lambda s, f: bool(s.government and s.government.slots), more="政策卡怎么选"),
    Lesson("eureka", "尤里卡和鼓舞：免费的一大截进度",
           "每个科技有一个「尤里卡」条件，每个市政有一个「鼓舞」条件，满足后这一项直接完成一大截。"
           "鼠标放在科技树上能看到条件，顺手能做到的就优先做。",
           lambda s, f: bool(s.tech and any(t.boosted or t.boost_desc for t in s.tech.available_techs)), more="尤里卡和鼓舞是什么"),
    Lesson("builder", "建造者：用次数换改良",
           "建造者默认有 3 次使用次数，每改良一格用一次，用完就消失。"
           "先改良奢侈品（每种奢侈品能给几座城加宜居度），再改加成资源和城市正在耕作的格子。",
           lambda s, f: _units(s, "BUILDER"), more="前 50 回合照着做"),
    Lesson("settler", "开拓者和选城址",
           "建城需要开拓者，造开拓者会让城市人口 -1。好城址：靠河、湖或海岸（淡水给住房），周围有奢侈品和丘陵。"
           "两座城之间至少要隔 3 格。",
           lambda s, f: _units(s, "SETTLER"), more="下一座城落在哪"),
    Lesson("pantheon", "万神殿：先到先得",
           "攒够信仰（标准速度 25 点）就能选一条万神殿信条，整局有效。别的文明选过的你就不能再选，所以信仰够了就早点选。",
           lambda s, f: bool(s.pantheon and not s.pantheon.has_pantheon and s.overview.faith >= 15), more="万神殿选哪个"),
    Lesson("governor", "总督：城市的长期加成",
           "完成特定市政会给总督头衔：可以任命一个新总督，或给已有的总督升级。"
           "总督派驻到城市后要几回合才生效，还会给这座城每回合 +8 忠诚度。",
           lambda s, f: bool(s.governors and s.governors.points_available > 0), more="总督先用谁"),
    Lesson("envoy", "使者和城邦",
           "使者派给城邦能拿奖励：派 1、3、6 个时各有一档。在某个城邦的使者最多且至少 3 个，就成为它的宗主国，拿它独有的强力加成。",
           lambda s, f: bool(s.envoys and s.envoys.tokens_available > 0), more="城邦怎么用"),
    Lesson("district", "区域和相邻加成",
           "学院、圣地、商业中心这些区域要单独占一格，产出取决于周围地形和其他区域（相邻加成）。"
           "城市人口 1、4、7…时各多一个区域名额，所以区域要挑好位置、早点规划。",
           lambda s, f: any((c.currently_building or "").upper().startswith("DISTRICT_") for c in s.cities)
           or any(o.item_name.startswith("DISTRICT_") for opts in s.production_options.values() for o in opts), more="区域放在哪加成高"),
    Lesson("housing", "住房：人口的天花板",
           "人口接近住房上限时增长会明显变慢，超过就几乎不长。淡水、粮仓、水渠、农场都加住房。",
           lambda s, f: any(c.housing and c.population >= c.housing - 1 for c in s.cities), more="住房不够怎么办"),
    Lesson("amenity", "宜居度：城市开不开心",
           "宜居度为负时城市减产，严重时出现叛军。改良奢侈品、娱乐区、部分政策卡和信条都能加宜居度。",
           lambda s, f: any(c.amenities <= 0 and c.population >= 3 for c in s.cities), more="宜居度是负的怎么办"),
    Lesson("loyalty", "忠诚度：城市会不会叛变",
           "附近别国的大城会拉低你城市的忠诚度，降到 0 城市会叛变。派总督（+8）最有效，提高宜居度、纪念碑也有用；光驻军没用，要配政策卡。",
           lambda s, f: any((c.loyalty_per_turn or 0) < 0 for c in s.cities), more="忠诚度在掉怎么办"),
    Lesson("era", "时代分：黄金时代和黑暗时代",
           "完成「历史性时刻」（第一个建某区域、发现自然奇观、遇到新文明等）会得时代分。"
           "换时代时分数够高进入黄金时代（有奖励），太低是黑暗时代（城市忠诚度压力大）。超过门槛的分不会带到下个时代。",
           lambda s, f: s.overview.turn >= 20 and s.overview.era_score > 0, more="时代分怎么拿"),
    Lesson("discount", "区域打六折",
           "建成的专业区总数追上你解锁的区域种类后，数量偏少的那几种区域会便宜约 40%。"
           "区域一放下去价格就锁定，所以打折时先放好占位，之后再慢慢造。",
           lambda s, f: _found(f, "区域打折中", "就有区域能打折"), more="区域为什么越来越贵"),
    Lesson("chop", "砍树：一次性换生产力",
           "建造者可以移除树林和雨林，马上给城市一笔生产力，加到正在造的东西上。"
           "科技和市政越多，砍一次给得越多，用来赶开拓者、区域和奇观最划算。",
           lambda s, f: _found(f, "回合") and _found(f, "砍 "), more="生产力太低，什么都造不动"),
    Lesson("dedication", "着力点：每个时代选一次",
           "换时代时要选一个着力点。黄金时代里它是强力加成，比如「雄伟壮丽」能用信仰买开拓者；"
           "普通和黑暗时代里它告诉你做什么能多拿时代分。",
           lambda s, f: _found(f, "着力点选"), more="时代分怎么拿"),
    Lesson("gold", "金币可以直接买东西",
           "城市生产界面可以用金币直接买单位和建筑（区域不能买），也能买地块。金币放着不会变多，攒够了就花。",
           lambda s, f: s.overview.gold >= 200, more="金币该花在哪"),
    Lesson("trade", "商人和贸易路线",
           "商人能开贸易路线，收益归出发的那座城：从新城去自己的大城，新城多粮食和生产力；去别国多金币。路上还会自动修路。"
           "路线数量上限来自「对外贸易」市政、商业中心和港口。",
           lambda s, f: _units(s, "TRADER") or any("TRADER" in (c.currently_building or "").upper() for c in s.cities), more="商人怎么用"),
    Lesson("great_people", "伟人：攒点数招募",
           "学院、工业区、商业中心等区域每回合给对应伟人点数，攒够就能招募；别的文明先攒够就会被抢走。"
           "点数不够时也能用金币或信仰「赞助」直接买，不想要的可以放弃、点数保留。",
           lambda s, f: bool(s.extras and any(g.cost and g.points >= 0.5 * g.cost for g in s.extras.great_people)), more="伟人怎么拿、怎么用"),
    Lesson("lux_trade", "多余的奢侈品拿去换",
           "每种奢侈品一份能给最多 4 座城加宜居度，同一种多出来的不会再加。打开外交界面和 AI 交易，换它们的奢侈品或者每回合金币。"
           "交易一般 30 回合到期，到期前记得续签。",
           lambda s, f: _found(f, "多余的奢侈品"), more="怎么和 AI 做交易"),
    Lesson("wonder", "奇观值不值得造",
           "奇观被别人抢先造好，投入的生产力基本拿不回来。前期城少时，开拓者和建造者通常比奇观划算；"
           "造之前在报告界面看看有没有别人在造。",
           lambda s, f: any((c.currently_building or "").upper().startswith("BUILDING_") and _found(f, "社区评价偏低")
                            for c in s.cities), more="奇观要不要造"),
    Lesson("defense", "敌人来了怎么守",
           "城市有自己的城防，造了古代城墙后城市能远程射击。把弓箭手放在城里或城边的丘陵上，近战单位挡在前面，受伤的单位撤回来回血。",
           lambda s, f: bool(s.threats), more="怎么守住一座城"),
    Lesson("religion", "宗教：大预言家",
           "宗教名额有限，靠圣地攒大预言家点数，拿到大预言家后在圣地创立宗教。名额被抢光就创不了了，想走宗教要早做圣地。",
           lambda s, f: _units(s, "PROPHET") or bool(s.overview.religions_max and s.overview.turn >= 30
                                                     and not s.overview.our_religion and _found(f, "宗教")), more="怎么创立宗教"),
    Lesson("route", "这局打算怎么赢",
           "赢法有五种，前 80 回合做的事差不多，之后要认准一条。「路线」页已经按你的文明先选好了，"
           "写着分几步、现在差什么，想换随时能换。",
           lambda s, f: bool(s.route) and s.overview.turn >= 8, more="五种赢法，第一局选哪条"),
    Lesson("government", "正式政体",
           "推完「政治哲学」就能选第一个正式政体，政策槽一下多出好几个。和平发展选古典共和，要打仗选寡头政体。",
           lambda s, f: _knows(s, "CIVIC_POLITICAL_PHILOSOPHY"), more="政体选哪个"),
    Lesson("plaza", "市政广场",
           "全国只能造一座，放在几座城中间，旁边的区域都会多拿加成，还送一个总督头衔。里面的建筑三选一：铺城、养大城、打仗。",
           lambda s, f: _knows(s, "CIVIC_STATE_WORKFORCE") and s.governors is not None and len(s.cities) >= 3, more="市政广场放哪，里面造什么"),
    Lesson("promotion", "晋升先留着",
           "晋升的那一下会当场回 50 血。单位不急着打的时候可以先留着，被打残了再点，等于多一条命。",
           lambda s, f: any(u.needs_promotion for u in s.units), more="晋升选什么"),
    Lesson("upgrade", "老兵可以升级",
           "有了新兵种，老单位站在自己领土上、这回合没动过，就能花金币升级，比重新造便宜，晋升也留着。一次升很多个之前，先插打折的政策卡。",
           lambda s, f: any(u.can_upgrade for u in s.units), more="兵怎么升级"),
    Lesson("strategic", "战略资源像仓库",
           "铁、马、硝石这些改良以后每回合进一点，造兵和升级时花掉。存满了就浪费，满了就造兵或者卖给 AI。",
           lambda s, f: bool(s.extras and any(x.amount > 0 for x in s.extras.strategic)), more="铁、石油这些战略资源不够"),
    Lesson("grievance", "不满：谁欠谁的账",
           "无缘无故宣战、占别人的城，对方对你的「不满」就涨，别的文明也会跟着讨厌你。先被人打再反击，名声上最划算。",
           lambda s, f: any(c.is_at_war for c in s.diplomacy) or _state(s, "DENOUNCED"), more="不满是什么"),
    Lesson("friend", "宣布友谊",
           "对方的脸变成笑的，就能宣布友谊：30 回合里谁也不能打谁，也更容易谈交易。挨着你的邻居最值得交。",
           lambda s, f: _state(s, "FRIENDLY"), more="怎么交朋友和结盟"),
    Lesson("alliance", "可以结盟了",
           "推完「文官制度」，已经宣布友谊的文明可以结盟。五种里挑和你路线对得上的，时间越久加成越高，还给外交支持。",
           lambda s, f: _knows(s, "CIVIC_CIVIL_SERVICE") and _state(s, "DECLARED_FRIEND"), more="怎么交朋友和结盟"),
    Lesson("congress", "世界议会",
           "每 30 回合开一次会，投几个决议。每个决议的第一票免费，所以都投；多投才花外交支持。投中结果就有外交胜利点。",
           lambda s, f: bool(s.race and (s.race.congress(s.overview.turn) or 99) <= 5), more="世界议会怎么投"),
    Lesson("favor", "外交支持能投票，也能卖",
           "当城邦的宗主国、结盟、换高级政体都会给外交支持。走外交胜利就全留着投票，不走的话留 50 左右，多的卖给 AI 换金币。",
           lambda s, f: (s.overview.diplomatic_favor or 0) >= 30, more="外交支持有什么用"),
    Lesson("repair", "被毁的要修",
           "被掠夺的区域和建筑不给产出：在城市的生产列表里选修复就行。农场、矿山让建造者去修，不消耗次数。",
           lambda s, f: _found(f, "被掠夺"), more="区域或建筑被掠夺了怎么修"),
    Lesson("project", "没东西造就做项目",
           "有区域的城能反复造对应的项目，给产出和伟人点数。学院区项目给科技，剧院广场给文化，都比空着强。",
           lambda s, f: any((c.currently_building or "").upper().startswith("PROJECT_") for c in s.cities) or _std(s) >= 110, more="一座城没东西可造了"),
    Lesson("midgame", "中期别迷路",
           "到这里最容易不知道干什么。打开「路线」页，挑第一个没打勾的目标去做，做完再看下一个。每回合都能这么走下去。",
           lambda s, f: _std(s) >= 100, more="打到中期，不知道做什么了"),
    Lesson("corps", "两个兵合成一个军团",
           "推完「民族主义」，两个挨着的同种陆军能合成军团，战斗力 +10。推完「动员」再加一个变成军队，+17。",
           lambda s, f: _knows(s, "CIVIC_NATIONALISM"), more="军团和军队怎么合成"),
    Lesson("spy", "间谍",
           "能偷科技、偷金币、搞破坏，也能留在自己家抓别人的间谍。造宇航中心的时候，一定要留一个守在那座城。",
           lambda s, f: _knows(s, "CIVIC_DIPLOMATIC_SERVICE") or _units(s, "SPY"), more="间谍怎么用"),
    Lesson("power", "后期的建筑要通电",
           "工厂、研究实验室这些要用电，没电效果只剩一半不到。在工业区造发电厂，能给 6 格以内的城供电；水坝和风电场也行。",
           lambda s, f: _built(s, "FACTORY", "RESEARCH_LAB", "BROADCAST"), more="电是什么，怎么通电"),
    Lesson("climate", "海平面会涨",
           "大家烧煤烧油多了，沿海低的格子会被淹。放区域前看格子有没有标「低地」，后期在沿海城造防洪堤。",
           lambda s, f: _built(s, "POWER_PLANT") or _knows(s, "TECH_REFINING"), more="海平面上升和天灾怎么办"),
    Lesson("tourism", "旅游就是换游客",
           "旅游会慢慢变成从各国来的游客。来访游客比每个别国自己的国内游客都多，就是文化胜利。商路和开放边境各多 25%。",
           lambda s, f: bool(s.race and s.race.tourism > 0), more="旅游和游客怎么算"),
    Lesson("artifact", "考古学家",
           "推完「自然历史」，有考古博物馆的城能造考古学家，去地图上的遗址挖文物。一座博物馆放三件，同时代、不同文明凑齐就翻倍。",
           lambda s, f: _knows(s, "CIVIC_NATURAL_HISTORY") and s.route == "文化", more="考古学家怎么用"),
    Lesson("park", "国家公园",
           "推完「自然保护」，用信仰买自然学家，去山边、海边风景好的地方建国家公园。要竖着的 4 格菱形，都归同一座城，上面不能有东西。",
           lambda s, f: _knows(s, "CIVIC_CONSERVATION") and s.route == "文化", more="国家公园怎么建"),
    Lesson("rock_band", "摇滚乐队",
           "推完「冷战」，用信仰买，专门派去国内游客最多的那个文明演出。它只对演出所在的文明有用，信仰攒一批一起派。",
           lambda s, f: _knows(s, "CIVIC_COLD_WAR") and s.route == "文化", more="摇滚乐队怎么用"),
    Lesson("space", "太空竞赛",
           "造宇航中心，把几个太空项目一个接一个做完。都在同一座城里做，放在生产力最高的那座，要平地。",
           lambda s, f: _knows(s, "TECH_ROCKETRY") or s.route == "科技" and _std(s) >= 200, more="科技胜利的最后几步"),
    Lesson("limit", "最后一回合是第几回合",
           "到了回合上限还没人赢，就比分数。标准速度是第 500 回合，快速第 330 回合。「路线」页写着照现在大约第几回合能赢。",
           lambda s, f: _std(s) >= 250, more="到最后一回合还没人赢怎么算"),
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
