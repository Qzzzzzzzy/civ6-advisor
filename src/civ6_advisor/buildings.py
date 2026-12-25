"""建筑和奇观的价值：中后期城市该造什么主要靠这张表。

分数是和 production.py 里开拓者（50）、建造者（45）、守城单位（75）同一把尺子的主观权重；
只对游戏说「这座城现在能造」的项目打分，所以前置建筑、科技不用在这里判断。
"""

from __future__ import annotations

# 特色建筑 → 它替代的通用建筑
UNIQUE_BUILDING_OF = {
    "MADRASA": "UNIVERSITY", "NAVIGATION_SCHOOL": "UNIVERSITY", "STAVE_CHURCH": "TEMPLE", "PRASAT": "TEMPLE",
    "ELECTRONICS_FACTORY": "FACTORY", "FILM_STUDIO": "BROADCAST_CENTER", "BASILIKOI_PAIDES": "BARRACKS",
    "ORDU": "STABLE", "SUKIENNICE": "MARKET", "GRAND_BAZAAR": "BANK", "TLACHTLI": "ARENA", "THERMAL_BATH": "ZOO",
    "PALGUM": "WATER_MILL", "MARAE": "AMPHITHEATER",
}

# 建筑 → (基础分, 合哪条路线（加分）, 为什么)
VALUE: dict[str, tuple[float, tuple[str, ...], str]] = {
    "LIBRARY": (23, ("科技",), "学院区的第一座建筑，科技和大科学家点数从这来"),
    "UNIVERSITY": (27, ("科技",), "科技的主要来源，中期每座学院区都该有"),
    "RESEARCH_LAB": (26, ("科技",), "后期科技大头，通了电更多"),
    "AMPHITHEATER": (17, ("文化",), "文化产出，还能放大作家的作品"),
    "MUSEUM_ART": (19, ("文化",), "放大艺术家的作品：文化和旅游"),
    "MUSEUM_ARTIFACT": (18, ("文化",), "能造考古学家挖文物：文化和旅游"),
    "BROADCAST_CENTER": (18, ("文化",), "后期文化，放大音乐家的作品"),
    "MARKET": (21, ("金币", "扩张", "外交"), "多一条商路的名额（这座城没有灯塔的话），外加金币"),
    "BANK": (17, ("金币",), "金币产出"),
    "STOCK_EXCHANGE": (16, ("金币",), "金币产出，通了电更多"),
    "LIGHTHOUSE": (20, ("海洋", "金币"), "多一条商路的名额（这座城没有市场的话），沿海城还加住房"),
    "SHIPYARD": (14, ("海洋",), "按港口的相邻加成给生产力"),
    "SEAPORT": (12, ("海洋",), "沿海格子多给金币，造舰队更快"),
    "WORKSHOP": (20, ("科技", "奇观", "征服"), "生产力：之后造什么都更快"),
    "FACTORY": (24, ("科技", "奇观", "征服"), "生产力能分给 6 格内的其他城，中期最值的建筑之一"),
    "COAL_POWER_PLANT": (15, (), "给周围的工厂、研究实验室供电"),
    "FOSSIL_FUEL_POWER_PLANT": (15, (), "给周围的工厂、研究实验室供电"),
    "POWER_PLANT": (17, ("科技",), "给周围供电，还加生产力和科技"),
    "SHRINE": (10, ("宗教",), "信仰和大预言家点数"),
    "TEMPLE": (11, ("宗教",), "信仰，能买使徒"),
    "ARENA": (11, ("征服",), "加宜居度"),
    "ZOO": (10, (), "宜居度能分给 6 格内的其他城"),
    "STADIUM": (10, (), "加宜居度和旅游"),
    "FERRIS_WHEEL": (10, (), "加宜居度"),
    "AQUARIUM": (10, (), "宜居度能分给附近的城"),
    "AQUATICS_CENTER": (9, (), "加宜居度和旅游"),
    "WATER_MILL": (15, ("人口",), "便宜，加粮和生产力"),
    "SEWER": (8, ("人口",), "加住房"),
    "BARRACKS": (7, ("征服",), "军事单位经验更快，加一点生产力和住房"),
    "STABLE": (7, ("征服",), "骑兵经验更快，加一点生产力和住房"),
    "ARMORY": (7, ("征服",), "军事单位经验更快"),
    "MILITARY_ACADEMY": (7, ("征服",), "能直接造军团和军队"),
    "GOV_WIDE": (26, ("扩张",), "祖先祠堂：造开拓者更快，新城送一个建造者"),
    "GOV_TALL": (24, ("外交",), "谒见厅：有总督的城加宜居度和住房，城少时选它"),
    "GOV_CONQUEST": (22, ("征服",), "军阀王座：攻下城市后全国生产力加成"),
    "GOV_FAITH": (24, ("宗教", "征服"), "大师礼拜堂：能用信仰买陆军"),
    "GOV_CITYSTATES": (22, ("外交",), "外交部：征召城邦军队更便宜、更强"),
    "GOV_SPIES": (22, (), "情报局：多一个间谍"),
    "GOV_SCIENCE": (28, ("科技",), "皇家学会：建造者能加速城市项目（包括太空项目）"),
    "GOV_CULTURE": (27, ("文化",), "国家历史博物馆：多 4 个巨作位"),
    "GOV_MILITARY": (24, ("征服",), "战争部：击杀敌人回血"),
    "CONSULATE": (12, ("外交",), "影响力点数，防间谍"),
    "CHANCERY": (12, ("外交",), "影响力点数，抓到间谍给科技"),
    "FOOD_MARKET": (9, ("人口",), "给粮食"),
    "SHOPPING_MALL": (9, ("文化",), "金币和旅游"),
    "FLOOD_BARRIER": (12, (), "海平面上升时保住沿海低地"),
}

# 值得专门造的奇观 → (合哪条路线，空 = 都行, 为什么)。只推荐给生产力最高的城，而且 20 回合内能造完
WONDER: dict[str, tuple[tuple[str, ...], str]] = {
    "PYRAMIDS": ((), "所有建造者多 1 次次数，还送一个建造者"),
    "ORACLE": ((), "花信仰买伟人更便宜，所在城区域多给伟人点"),
    "ETEMENANKI": ((), "沼泽和泛滥平原多给科技和生产力"),
    "TEMPLE_ARTEMIS": ((), "周围营地、牧场、种植园多的话宜居度大涨"),
    "COLOSSEUM": ((), "6 格内的城都加宜居度、文化和忠诚"),
    "MAUSOLEUM_AT_HALICARNASSUS": (("海洋", "科技"), "沿海格子加产出，大工程师多用一次"),
    "KILWA_KISIWANI": (("外交",), "当宗主国的城邦类型越多加成越高"),
    "FORBIDDEN_CITY": ((), "多一个通配政策槽"),
    "GREAT_ZIMBABWE": (("金币",), "多一条商路，商路金币更多"),
    "RUHR_VALLEY": (("科技", "奇观"), "所在城生产力 +20%"),
    "BIG_BEN": (("金币",), "多一个经济槽，国库金币增加"),
    "OXFORD_UNIVERSITY": (("科技",), "所在城科技 +20%，送两项科技"),
    "BOLSHOI_THEATRE": (("文化",), "送两项市政，多巨作位"),
    "HERMITAGE": (("文化",), "4 个艺术品位"),
    "EIFFEL_TOWER": (("文化",), "全国魅力提高，方便国家公园和度假村"),
    "CRISTO_REDENTOR": (("文化",), "海滨度假村旅游翻倍"),
    "AMUNDSEN_SCOTT_RESEARCH_STATION": (("科技",), "全国科技加成"),
    "HAGIA_SOPHIA": (("宗教",), "传教士和使徒多传教 1 次"),
    "MONT_ST_MICHEL": (("宗教", "文化"), "使徒都带殉道者，死后留下遗物"),
}

# 城市项目 → (分, 合哪条路线, 中文名, 为什么)
PROJECT: dict[str, tuple[float, tuple[str, ...], str, str]] = {
    "PROJECT_ENHANCE_DISTRICT_CAMPUS": (5, ("科技",), "学院区项目", "没有更好的可造时，换科技和大科学家点数"),
    "PROJECT_ENHANCE_DISTRICT_THEATER": (5, ("文化",), "剧院广场项目", "没有更好的可造时，换文化和伟人点数"),
    "PROJECT_ENHANCE_DISTRICT_COMMERCIAL_HUB": (4, ("金币",), "商业中心项目", "没有更好的可造时，换金币和大商人点数"),
    "PROJECT_ENHANCE_DISTRICT_INDUSTRIAL_ZONE": (4, ("奇观",), "工业区项目", "没有更好的可造时，换大工程师点数"),
    "PROJECT_ENHANCE_DISTRICT_HOLY_SITE": (4, ("宗教",), "圣地项目", "没有更好的可造时，换信仰和大预言家点数"),
    "PROJECT_ENHANCE_DISTRICT_HARBOR": (3, ("海洋",), "港口项目", "没有更好的可造时，换金币和海军伟人点数"),
    "PROJECT_ENHANCE_DISTRICT_ENCAMPMENT": (3, ("征服",), "军营项目", "没有更好的可造时，换大将军点数"),
    "PROJECT_BREAD_AND_CIRCUSES": (4, (), "面包与马戏", "忠诚度告急时用：这座城和周围的城忠诚度上升"),
    "PROJECT_LAUNCH_EARTH_SATELLITE": (62, ("科技",), "发射卫星", "科技胜利第一步"),
    "PROJECT_LAUNCH_MOON_LANDING": (62, ("科技",), "登月", "科技胜利第二步"),
    "PROJECT_LAUNCH_MARS_BASE": (64, ("科技",), "火星基地", "科技胜利第三步"),
    "PROJECT_LAUNCH_MARS_HABITATION": (62, ("科技",), "火星居住舱", "科技胜利的火星项目，三个都做完就赢"),
    "PROJECT_LAUNCH_MARS_HYDROPONICS": (62, ("科技",), "火星水培舱", "科技胜利的火星项目，三个都做完就赢"),
    "PROJECT_LAUNCH_MARS_REACTOR": (62, ("科技",), "火星反应堆", "科技胜利的火星项目，三个都做完就赢"),
    "PROJECT_LAUNCH_EXOPLANET_EXPEDITION": (70, ("科技",), "系外行星远征", "最后一个项目，飞船出发以后飞到就赢"),
    "PROJECT_ORBITAL_LASER": (58, ("科技",), "轨道激光站", "飞船每回合多飞 1 光年，可以反复造"),
    "PROJECT_TERRESTRIAL_LASER": (58, ("科技",), "地面激光站", "飞船每回合多飞 1 光年，可以反复造"),
}


def generic(item: str) -> str:
    k = item.upper().removeprefix("BUILDING_")
    return UNIQUE_BUILDING_OF.get(k, k)


def _speed(turns: int) -> float:
    """越久越不划算。"""
    return max(0, turns - 8) * 0.9 if turns > 0 else 0.0


def building_score(item: str, turns: int, focus, *, amenity_bad: bool = False, housing_full: bool = False,
                   settling: bool = False, cities: int = 1) -> tuple[float, str]:
    """(分数, 理由)；不认识或不值得专门造的返回 (0, "")。"""
    k = generic(item)
    if k not in VALUE:
        return 0.0, ""
    base, fit, why = VALUE[k]
    s = base + (9 if set(fit) & set(focus[:2]) else 4 if set(fit) & set(focus) else 0) - _speed(turns)
    if k in ("ARENA", "ZOO", "STADIUM", "FERRIS_WHEEL", "AQUARIUM", "AQUATICS_CENTER") and amenity_bad:
        s, why = s + 16, "有城市宜居度为负，" + why
    if k in ("SEWER", "GOV_TALL", "LIGHTHOUSE") and housing_full:
        s, why = s + 10, "住房满了，" + ("沿海的灯塔加住房，还多一条商路的名额" if k == "LIGHTHOUSE" else why)
    if k == "GOV_WIDE" and not settling:
        s -= 14
    if k == "GOV_TALL" and cities > 6:
        s -= 6
    if k in ("SHRINE", "TEMPLE") and "宗教" not in focus:
        s -= 3
    return max(1.0, s), why


def wonder_score(item: str, turns: int, focus) -> tuple[float, str]:
    fit, why = WONDER.get(item.upper().removeprefix("BUILDING_"), (None, ""))
    if fit is None or turns <= 0 or turns > 20:
        return 0.0, ""
    if fit and not set(fit) & set(focus):
        return 0.0, ""
    return max(1.0, 24 + (6 if "奇观" in focus else 0) + (4 if fit else 0) - _speed(turns)), f"{why}；{turns} 回合能造完"


def project_score(item: str, focus) -> tuple[float, str]:
    v = PROJECT.get(item.upper())
    if not v:
        return 0.0, ""
    base, fit, _, why = v
    if item.upper().startswith("PROJECT_LAUNCH_") and "科技" not in focus[:2]:  # 不走科技胜利也能顺手做，但不压过正事
        base -= 25
    return base + (2 if set(fit) & set(focus) else 0), why
