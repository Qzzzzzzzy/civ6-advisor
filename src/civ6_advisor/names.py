"""游戏内部类型名 → 玩家看得懂的名字。

优先用从玩家自己的游戏里读到的名字（gamenames.py），和屏幕上看到的一字不差；
还没读到时用下面手写的译名，没收录的保持原样。
"""

from __future__ import annotations

import re

GAME: dict[str, str] = {}  # 从游戏里读到的：UNIT_BUILDER → 建造者
_swap: tuple[re.Pattern, dict[str, str]] | None = None

UNITS = {
    "WARRIOR": "勇士", "SLINGER": "投石兵", "ARCHER": "弓箭手", "SPEARMAN": "枪兵", "HEAVY_CHARIOT": "重型战车",
    "HORSEMAN": "骑手", "HORSE_ARCHER": "骑射手", "SWORDSMAN": "剑士", "CATAPULT": "投石机", "GALLEY": "桨帆船",
    "QUADRIREME": "四段帆船", "SCOUT": "侦察兵", "BUILDER": "建造者", "SETTLER": "开拓者", "TRADER": "商人",
    "MAN_AT_ARMS": "重装步兵", "CROSSBOWMAN": "弩手", "PIKEMAN": "长枪兵", "KNIGHT": "骑士", "TREBUCHET": "抛石机",
    "COURSER": "轻骑兵", "MUSKETMAN": "火枪手", "BOMBARD": "射石炮", "FIELD_CANNON": "野战炮", "CAVALRY": "骑兵",
    "CUIRASSIER": "胸甲骑兵", "LINE_INFANTRY": "线列步兵", "PIKE_AND_SHOT": "长矛火枪兵", "INFANTRY": "步兵",
    "ARTILLERY": "火炮", "TANK": "坦克", "MACHINE_GUN": "机枪", "ANTI_TANK_GUN": "反坦克炮", "AT_CREW": "反坦克炮",
    "MODERN_ARMOR": "现代装甲", "MECHANIZED_INFANTRY": "机械化步兵", "ROCKET_ARTILLERY": "火箭炮",
    "FRIGATE": "护卫舰", "IRONCLAD": "铁甲舰", "DESTROYER": "驱逐舰", "BATTLESHIP": "战列舰", "SUBMARINE": "潜艇",
    "PRIVATEER": "私掠船", "CARAVEL": "轻帆船", "AIRCRAFT_CARRIER": "航空母舰", "BIPLANE": "双翼飞机",
    "FIGHTER": "战斗机", "BOMBER": "轰炸机", "MISSIONARY": "传教士", "APOSTLE": "使徒", "SPY": "间谍",
    "AZTEC_EAGLE_WARRIOR": "雄鹰战士", "NUBIAN_PITATI": "皮塔提弓箭手", "PERSIAN_IMMORTAL": "长生军",
    "ROMAN_LEGION": "罗马军团", "SCYTHIAN_HORSE_ARCHER": "萨卡弓骑手", "SUMERIAN_WAR_CART": "苏美尔战车",
    "SKIRMISHER": "散兵", "HELICOPTER": "直升机", "MODERN_AT": "现代反坦克兵", "MISSILE_CRUISER": "导弹巡洋舰",
    "NUCLEAR_SUBMARINE": "核潜艇", "JET_FIGHTER": "喷气战斗机", "JET_BOMBER": "喷气轰炸机", "ANTIAIR_GUN": "高射炮",
    "MOBILE_SAM": "机动防空导弹", "WARRIOR_MONK": "武僧", "INQUISITOR": "审判官", "GURU": "宗师", "ROCK_BAND": "摇滚乐队",
    "RANGER": "游侠", "SPEC_OPS": "特种部队", "MILITARY_ENGINEER": "军事工程师", "ARCHAEOLOGIST": "考古学家",
    "NATURALIST": "自然学家", "MEDIC": "医疗兵", "SUPPLY_CONVOY": "补给车队", "BATTERING_RAM": "攻城槌",
    "SIEGE_TOWER": "攻城塔", "OBSERVATION_BALLOON": "观测气球", "GIANT_DEATH_ROBOT": "巨型死亡机器人",
}

RESOURCES = {
    "IRON": "铁", "HORSES": "马", "NITER": "硝石", "COAL": "煤", "OIL": "石油", "ALUMINUM": "铝", "URANIUM": "铀",
    "WHEAT": "小麦", "RICE": "稻米", "CATTLE": "牛", "SHEEP": "羊", "DEER": "鹿", "BANANAS": "香蕉", "FISH": "鱼",
    "CRABS": "螃蟹", "STONE": "石头", "COPPER": "铜", "MAIZE": "玉米",
    "IVORY": "象牙", "SILK": "丝绸", "WINE": "葡萄酒", "SPICES": "香料", "SUGAR": "糖", "TEA": "茶", "COFFEE": "咖啡",
    "COTTON": "棉花", "DYES": "染料", "FURS": "皮毛", "INCENSE": "熏香", "JADE": "玉石", "MARBLE": "大理石",
    "MERCURY": "水银", "PEARLS": "珍珠", "SALT": "盐", "SILVER": "银", "GOLD": "黄金", "DIAMONDS": "钻石",
    "TOBACCO": "烟草", "TRUFFLES": "松露", "WHALES": "鲸鱼", "CITRUS": "柑橘", "COCOA": "可可", "GYPSUM": "石膏",
    "AMBER": "琥珀", "OLIVES": "橄榄", "HONEY": "蜂蜜", "TURTLES": "海龟",
}


def unit_cn(unit_type: str) -> str:
    key = unit_type.upper().removeprefix("UNIT_").removeprefix("BARBARIAN_")
    return GAME.get(f"UNIT_{key}") or UNITS.get(key, key.replace("_", " ").title())


def resource_cn(name: str) -> str:
    key = name.upper().removeprefix("RESOURCE_")
    return GAME.get(f"RESOURCE_{key}") or RESOURCES.get(key, key.title())


BUILDINGS = {
    "PALACE": "宫殿", "MONUMENT": "纪念碑", "GRANARY": "粮仓", "WATER_MILL": "水磨", "WALLS": "古城墙",
    "CASTLE": "中世纪城墙", "STAR_FORT": "星形要塞", "SHRINE": "神社", "TEMPLE": "神庙", "LIBRARY": "图书馆",
    "UNIVERSITY": "大学", "RESEARCH_LAB": "研究实验室", "MARKET": "市场", "BANK": "银行", "STOCK_EXCHANGE": "证券交易所",
    "AMPHITHEATER": "圆形剧场", "MUSEUM_ART": "艺术博物馆", "MUSEUM_ARTIFACT": "考古博物馆", "ARENA": "竞技场",
    "ZOO": "动物园", "BARRACKS": "兵营", "STABLE": "马厩", "ARMORY": "军械库", "LIGHTHOUSE": "灯塔",
    "SHIPYARD": "造船厂", "WORKSHOP": "工作坊", "FACTORY": "工厂", "POWER_PLANT": "发电厂", "SEWER": "下水道",
    "BROADCAST_CENTER": "广播中心", "AIRPORT": "机场", "HANGAR": "机库",
    "SEAPORT": "海港", "MILITARY_ACADEMY": "军事学院", "STADIUM": "体育场", "FERRIS_WHEEL": "摩天轮",
    "AQUARIUM": "水族馆", "AQUATICS_CENTER": "水上运动中心", "COAL_POWER_PLANT": "燃煤发电厂",
    "FOSSIL_FUEL_POWER_PLANT": "燃油发电厂", "GOV_WIDE": "祖先祠堂", "GOV_TALL": "谒见厅", "GOV_CONQUEST": "军阀王座",
    "GOV_FAITH": "大师礼拜堂", "GOV_CITYSTATES": "外交部", "GOV_SPIES": "情报局", "GOV_SCIENCE": "皇家学会",
    "GOV_CULTURE": "国家历史博物馆", "GOV_MILITARY": "战争部", "CONSULATE": "领事馆", "CHANCERY": "大使馆",
    "FOOD_MARKET": "食品市场", "SHOPPING_MALL": "购物中心", "FLOOD_BARRIER": "防洪堤",
    # 特色建筑
    "MADRASA": "伊斯兰学校", "NAVIGATION_SCHOOL": "航海学校", "STAVE_CHURCH": "木板教堂", "PRASAT": "塔寺",
    "ELECTRONICS_FACTORY": "电子厂", "FILM_STUDIO": "电影制片厂", "BASILIKOI_PAIDES": "皇家侍从学校", "ORDU": "斡耳朵",
    "SUKIENNICE": "纺织会馆", "GRAND_BAZAAR": "大巴扎", "TLACHTLI": "球场", "THERMAL_BATH": "温泉浴场",
    "PALGUM": "水渠磨坊", "MARAE": "毛利会堂",
    # 奇观
    "STONEHENGE": "巨石阵", "PYRAMIDS": "金字塔", "HANGING_GARDENS": "空中花园", "ORACLE": "神谕所",
    "TEMPLE_ARTEMIS": "阿尔忒弥斯神庙", "GREAT_BATH": "大浴场", "ETEMENANKI": "巴别塔神庙", "COLOSSUS": "巨像",
    "GREAT_LIGHTHOUSE": "大灯塔", "PETRA": "佩特拉古城", "TERRACOTTA_ARMY": "兵马俑", "COLOSSEUM": "罗马斗兽场",
    "GREAT_LIBRARY": "大图书馆", "MAHABODHI_TEMPLE": "摩诃菩提寺", "APADANA": "阿帕达纳宫", "JEBEL_BARKAL": "博尔戈尔山",
    "MAUSOLEUM_AT_HALICARNASSUS": "摩索拉斯陵墓", "STATUE_OF_ZEUS": "宙斯像", "MACHU_PICCHU": "马丘比丘",
    "HAGIA_SOPHIA": "圣索菲亚大教堂", "CHICHEN_ITZA": "奇琴伊察", "ANGKOR_WAT": "吴哥窟", "ALHAMBRA": "阿尔罕布拉宫",
    "MONT_ST_MICHEL": "圣米歇尔山", "KILWA_KISIWANI": "基尔瓦基斯瓦尼", "UNIVERSITY_SANKORE": "桑科雷大学",
    "GREAT_ZIMBABWE": "大津巴布韦", "FORBIDDEN_CITY": "紫禁城", "POTALA_PALACE": "布达拉宫", "TAJ_MAHAL": "泰姬陵",
    "VENETIAN_ARSENAL": "威尼斯军械库", "CASA_DE_CONTRATACION": "交易之家", "HUEY_TEOCALLI": "大神庙",
    "ST_BASILS_CATHEDRAL": "圣瓦西里主教座堂", "MEENAKSHI_TEMPLE": "米纳克希神庙", "TORRE_DE_BELEM": "贝伦塔",
    "BIG_BEN": "大本钟", "HERMITAGE": "冬宫", "RUHR_VALLEY": "鲁尔山谷", "OXFORD_UNIVERSITY": "牛津大学",
    "BOLSHOI_THEATRE": "莫斯科大剧院", "ORSZAGHAZ": "匈牙利国会大厦", "PANAMA_CANAL": "巴拿马运河",
    "STATUE_LIBERTY": "自由女神像", "EIFFEL_TOWER": "埃菲尔铁塔", "BROADWAY": "百老汇", "CRISTO_REDENTOR": "基督像",
    "ESTADIO_DO_MARACANA": "马拉卡纳体育场", "GOLDEN_GATE_BRIDGE": "金门大桥", "SYDNEY_OPERA_HOUSE": "悉尼歌剧院",
    "AMUNDSEN_SCOTT_RESEARCH_STATION": "阿蒙森-斯科特科考站", "BIOSPHERE": "生物圈",
}

DISTRICTS = {
    "CITY_CENTER": "市中心", "CAMPUS": "学院区", "THEATER": "剧院广场", "HOLY_SITE": "圣地",
    "COMMERCIAL_HUB": "商业中心", "HARBOR": "港口", "INDUSTRIAL_ZONE": "工业区", "ENCAMPMENT": "军营",
    "ENTERTAINMENT_COMPLEX": "娱乐中心", "WATER_ENTERTAINMENT_COMPLEX": "水上乐园", "AQUEDUCT": "引水渠",
    "NEIGHBORHOOD": "社区", "SPACEPORT": "宇航中心", "GOVERNMENT": "市政广场", "DIPLOMATIC_QUARTER": "外交区",
    "DAM": "水坝", "CANAL": "运河", "AERODROME": "航空港", "PRESERVE": "保护区",
}


def production_cn(item: str | None) -> str:
    """生产项类型名 → 中文。空闲返回 ''，项目（无法识别）返回 '城市项目'。"""
    if not item or item.lower() in ("nothing", "none"):
        return ""
    if item == "UNKNOWN":
        return "城市项目"
    if item in GAME:
        return GAME[item]
    if item.startswith("UNIT_"):
        return unit_cn(item)
    if item.startswith("BUILDING_"):
        k = item.removeprefix("BUILDING_")
        return BUILDINGS.get(k, k.replace("_", " ").title())
    if item.startswith("DISTRICT_"):
        k = item.removeprefix("DISTRICT_")
        return DISTRICTS.get(k, k.replace("_", " ").title())
    if item.startswith("PROJECT_"):
        from civ6_advisor.buildings import PROJECT

        return PROJECT[item][2] if item in PROJECT else "城市项目"
    return item  # 已经是中文或其他格式


def is_idle(item: str | None) -> bool:
    return not item or item.lower() in ("nothing", "none")


# 还没从游戏里读到名字时用的译名；读到以后以游戏里的叫法为准
TECH_CIVIC_CN = {f"TECH_{k}": v for k, v in {
    "POTTERY": "制陶术", "ANIMAL_HUSBANDRY": "畜牧业", "MINING": "采矿业", "SAILING": "航海术", "ASTROLOGY": "占星术", "IRRIGATION": "灌溉",
    "WRITING": "书写", "ARCHERY": "弓术", "MASONRY": "石工术", "BRONZE_WORKING": "青铜器", "THE_WHEEL": "轮子", "CURRENCY": "货币",
    "CELESTIAL_NAVIGATION": "天文导航", "HORSEBACK_RIDING": "骑马术", "IRON_WORKING": "铁器加工", "SHIPBUILDING": "造船术",
    "MATHEMATICS": "数学", "CONSTRUCTION": "建造", "ENGINEERING": "工程学", "BUTTRESS": "扶壁", "APPRENTICESHIP": "学徒", "MACHINERY": "机械",
    "EDUCATION": "教育", "STIRRUPS": "马镫", "MILITARY_TACTICS": "军事战术", "MILITARY_ENGINEERING": "军事工程", "CASTLES": "城堡",
    "CARTOGRAPHY": "制图学", "MASS_PRODUCTION": "批量生产", "BANKING": "银行业", "GUNPOWDER": "火药", "PRINTING": "印刷术",
    "SQUARE_RIGGING": "横帆装置", "ASTRONOMY": "天文学", "METAL_CASTING": "金属铸造", "SIEGE_TACTICS": "攻城战术",
    "INDUSTRIALIZATION": "工业化", "SCIENTIFIC_THEORY": "科学理论", "BALLISTICS": "弹道学", "MILITARY_SCIENCE": "军事科学",
    "STEAM_POWER": "蒸汽动力", "SANITATION": "卫生设备", "ECONOMICS": "经济学", "RIFLING": "膛线", "FLIGHT": "飞行",
    "REPLACEABLE_PARTS": "可替换零件", "STEEL": "钢铁", "REFINING": "精炼", "ELECTRICITY": "电力", "RADIO": "无线电", "CHEMISTRY": "化学",
    "COMBUSTION": "内燃机", "ADVANCED_FLIGHT": "高级飞行", "ROCKETRY": "火箭学", "ADVANCED_BALLISTICS": "高级弹道学",
    "COMBINED_ARMS": "诸兵种协同", "PLASTICS": "塑料", "COMPUTERS": "计算机", "NUCLEAR_FISSION": "核裂变", "SYNTHETIC_MATERIALS": "合成材料",
    "TELECOMMUNICATIONS": "电信", "SATELLITES": "卫星", "GUIDANCE_SYSTEMS": "制导系统", "LASERS": "激光", "COMPOSITES": "复合材料",
    "STEALTH_TECHNOLOGY": "隐形技术", "ROBOTICS": "机器人技术", "NUCLEAR_FUSION": "核聚变", "NANOTECHNOLOGY": "纳米技术",
    "SEASTEADS": "海上家园", "ADVANCED_AI": "高级人工智能", "ADVANCED_POWER_CELLS": "高级动力电池", "CYBERNETICS": "控制论",
    "SMART_MATERIALS": "智能材料", "PREDICTIVE_SYSTEMS": "预测系统", "OFFWORLD_MISSION": "地外任务", "FUTURE_TECH": "未来科技",
}.items()} | {f"CIVIC_{k}": v for k, v in {
    "CODE_OF_LAWS": "法典", "CRAFTSMANSHIP": "工匠技艺", "FOREIGN_TRADE": "对外贸易", "MILITARY_TRADITION": "军事传统",
    "STATE_WORKFORCE": "国家劳动力", "EARLY_EMPIRE": "早期帝国", "MYSTICISM": "神秘主义", "GAMES_RECREATION": "游戏与娱乐",
    "POLITICAL_PHILOSOPHY": "政治哲学", "DRAMA_POETRY": "戏剧与诗歌", "MILITARY_TRAINING": "军事训练", "DEFENSIVE_TACTICS": "防御战术",
    "RECORDED_HISTORY": "有记载的历史", "THEOLOGY": "神学", "NAVAL_TRADITION": "航海传统", "FEUDALISM": "封建主义",
    "CIVIL_SERVICE": "文官制度", "MERCENARIES": "雇佣兵", "MEDIEVAL_FAIRES": "中世纪集市", "GUILDS": "行会", "DIVINE_RIGHT": "君权神授",
    "EXPLORATION": "探索", "HUMANISM": "人文主义", "DIPLOMATIC_SERVICE": "外交部门", "REFORMED_CHURCH": "宗教改革", "MERCANTILISM": "重商主义",
    "THE_ENLIGHTENMENT": "启蒙运动", "COLONIALISM": "殖民主义", "CIVIL_ENGINEERING": "土木工程", "NATIONALISM": "民族主义",
    "OPERA_BALLET": "歌剧与芭蕾", "NATURAL_HISTORY": "自然历史", "URBANIZATION": "城市化", "SCORCHED_EARTH": "焦土政策",
    "CONSERVATION": "自然保护", "CAPITALISM": "资本主义", "MASS_MEDIA": "大众媒体", "MOBILIZATION": "动员", "IDEOLOGY": "意识形态",
    "NUCLEAR_PROGRAM": "核计划", "SUFFRAGE": "选举权", "TOTALITARIANISM": "极权主义", "CLASS_STRUGGLE": "阶级斗争",
    "CULTURAL_HERITAGE": "文化遗产", "COLD_WAR": "冷战", "PROFESSIONAL_SPORTS": "职业体育", "RAPID_DEPLOYMENT": "快速部署",
    "SPACE_RACE": "太空竞赛", "ENVIRONMENTALISM": "环境保护主义", "GLOBALIZATION": "全球化", "SOCIAL_MEDIA": "社交媒体",
    "NEAR_FUTURE_GOVERNANCE": "近未来治理", "VENTURE_POLITICS": "风险政治", "DISTRIBUTED_SOVEREIGNTY": "分布式主权",
    "OPTIMIZATION_IMPERATIVE": "最优化命令", "INFORMATION_WARFARE": "信息战", "GLOBAL_WARMING_MITIGATION": "减缓全球变暖",
    "CULTURAL_HEGEMONY": "文化霸权", "EXODUS_IMPERATIVE": "外迁命令", "SMART_POWER_DOCTRINE": "巧实力主义", "FUTURE_CIVIC": "未来市政",
}.items()}

# 建议和攻略里会提到的政策卡、总督、政体
POLICY_CN = {f"POLICY_{k}": v for k, v in {
    "GOD_KING": "君主崇拜", "URBAN_PLANNING": "城市规划", "ILKUM": "伊尔库姆", "COLONIZATION": "殖民", "CORVEE": "徭役", "DISCIPLINE": "纪律",
    "SURVEY": "勘探", "AGOGE": "斯巴达教育", "MANEUVER": "演习", "CONSCRIPTION": "征兵", "LIMITANEI": "边防军", "SERFDOM": "农奴制",
    "FEUDAL_CONTRACT": "封建契约", "PROFESSIONAL_ARMY": "职业军队", "NATURAL_PHILOSOPHY": "自然哲学", "AESTHETICS": "美学", "SCRIPTURE": "经文",
    "RATIONALISM": "理性主义", "REVELATION": "启示", "CHARISMATIC_LEADER": "魅力领袖", "DIPLOMATIC_LEAGUE": "外交联盟",
    "ONLINE_COMMUNITIES": "在线社区", "HERITAGE_TOURISM": "遗产旅游", "SATELLITE_BROADCASTS": "卫星广播",
    "INTEGRATED_SPACE_CELL": "综合太空单元", "INTERNATIONAL_SPACE_AGENCY": "国际空间站", "FIVE_YEAR_PLAN": "五年计划",
}.items()}
GOVERNOR_CN = {
    "GOVERNOR_THE_RESOURCE_MANAGER": "马格努斯", "GOVERNOR_THE_EDUCATOR": "平哥拉", "GOVERNOR_THE_BUILDER": "梁", "GOVERNOR_THE_AMBASSADOR": "阿玛尼",
    "GOVERNOR_THE_DEFENDER": "维克托", "GOVERNOR_THE_MERCHANT": "雷娜", "GOVERNOR_THE_CARDINAL": "莫克夏", "GOVERNOR_IBRAHIM": "易卜拉欣",
}
GOVERNMENT_CN = {f"GOVERNMENT_{k}": v for k, v in {
    "OLIGARCHY": "寡头政体", "CLASSICAL_REPUBLIC": "古典共和", "AUTOCRACY": "独裁统治", "MONARCHY": "君主制", "MERCHANT_REPUBLIC": "商人共和国",
    "THEOCRACY": "神权政治", "FASCISM": "法西斯主义", "COMMUNISM": "共产主义", "DEMOCRACY": "民主主义", "CORPORATE_LIBERTARIANISM": "企业自由主义",
    "DIGITAL_DEMOCRACY": "数字民主", "SYNTHETIC_TECHNOCRACY": "合成技术官僚",
}.items()}
_PROMOTION_CN = {"PROVISION": "供给", "CONNOISSEUR": "鉴赏家", "RESEARCHER": "研究员", "GROUNDBREAKER": "破土动工"}  # 总督头衔：类型名的结尾 → 译名


def building_cn(k: str) -> str:
    """BUILDING_ 后面那段 → 名字。"""
    return GAME.get("BUILDING_" + k) or BUILDINGS.get(k, k.replace("_", " ").title())


def policy_cn(k: str) -> str:
    return GAME.get("POLICY_" + k) or POLICY_CN.get("POLICY_" + k, k.replace("_", " ").title())


def governor_cn(t: str) -> str:
    return GAME.get(t) or GOVERNOR_CN.get(t, t)


def type_name(t: str, sit=None) -> str:
    """科技/市政/改良等类型名 → 名字：先查本局可选科技市政，再查资料库，最后美化类型名。"""
    if not t:
        return ""
    if sit is not None and sit.tech:
        for o in sit.tech.available_techs:
            if o.tech_type == t:
                return o.name
        for o in sit.tech.available_civics:
            if o.civic_type == t:
                return o.name
    if t in GAME:
        return GAME[t]
    try:
        from civ6_advisor.kb import get_kb

        n = get_kb().names.get(t)
        if n and n != t:
            return n
    except Exception:  # noqa: BLE001
        pass
    from civ6_advisor.facts import IMPROVEMENT_CN

    if t in TECH_CIVIC_CN:
        return TECH_CIVIC_CN[t]
    if t in IMPROVEMENT_CN:
        return IMPROVEMENT_CN[t]
    if t.startswith("RESOURCE_"):
        return resource_cn(t)
    for pre in ("TECHNOLOGY_", "TECH_", "CIVIC_", "IMPROVEMENT_"):
        t = t.removeprefix(pre)
    return t.replace("_", " ").title()


# ------------------------------------------------------------------ 用游戏里的叫法

# 又是名字又是平常说话用的词，不在句子里替换
_PLAIN_WORDS = {"市场", "银行", "机场", "工厂", "商人", "骑士", "步兵", "骑兵", "港口", "运河", "社区", "石头", "黄金", "间谍", "大学", "火炮"}
_quoted: dict[str, str] = {}  # 科技、市政、政策卡的名字多半也是平常的词，只换「」里的
_QUOTE = re.compile("「([^「」]{1,12})」")


def _own_names() -> dict[str, str]:
    """手写的译名：类型名 → 中文。这些词在句子里一看就是专有名词。"""
    from civ6_advisor.facts import IMPROVEMENT_CN

    return ({f"UNIT_{k}": v for k, v in UNITS.items()} | {f"BUILDING_{k}": v for k, v in BUILDINGS.items()}
            | {f"DISTRICT_{k}": v for k, v in DISTRICTS.items()} | {f"RESOURCE_{k}": v for k, v in RESOURCES.items()}
            | {k: v for k, v in IMPROVEMENT_CN.items()} | GOVERNOR_CN | GOVERNMENT_CN)


def use_game_names(table: dict[str, str]) -> None:
    """换上从游戏里读到的名字。规则里写死的句子也会跟着换（localize）。"""
    global _swap
    GAME.clear()
    GAME.update({str(k): str(v) for k, v in table.items()})
    _english.clear()
    _quoted.clear()
    _quoted.update({cn: GAME[t] for t, cn in (TECH_CIVIC_CN | POLICY_CN).items() if t in GAME and GAME[t] != cn})
    for tail, cn in _PROMOTION_CN.items():
        real = next((v for k, v in GAME.items() if k.startswith("GOVERNOR_PROMOTION_") and k.endswith(tail)), cn)
        if real != cn:
            _quoted[cn] = real
    own = _own_names()
    known = {v: k for k, v in own.items()}  # 译名 → 类型名
    change = {cn: GAME[t] for cn, t in known.items()
              if t in GAME and GAME[t] != cn and len(cn) >= 2 and cn not in _PLAIN_WORDS and list(own.values()).count(cn) == 1}
    if not change:
        _swap = None
        return
    # 所有译名从长到短一起匹配：「长枪兵」先认出来，就不会把里面的「枪兵」换掉；游戏里的叫法也算已知，不会换两次
    words = sorted({*known, *change.values()}, key=len, reverse=True)
    _swap = re.compile("|".join(re.escape(w) for w in words if len(w) >= 2)), change


# 文明攻略里没译出来的英文名：按类型名去游戏里找中文。拼写和类型名对不上的写在这里
_SPELLING = {"colonisation": "colonization", "manoeuvre": "maneuver", "ancestral hall": "gov wide", "audience chamber": "gov tall",
             "grand master's chapel": "gov faith", "moksha": "the cardinal", "liang": "the builder"}
_LATIN = re.compile(r"[A-Z][A-Za-z'’\-]*(?: (?:of the |of |the |and )?[A-Z][A-Za-z'’\-]*)*")
_english: dict[str, str] = {}


def _english_names() -> dict[str, str]:
    """类型名里的英文 → 中文：POLICY_CIVIL_PRESTIGE → civil prestige；特色单位去掉前面的文明名也认。"""
    if not _english:
        table = TECH_CIVIC_CN | POLICY_CN | _own_names() | GAME
        words = {t: t.split("_")[1:] for t in table if "_" in t and not t.startswith(("PROJECT_", "GOVERNOR_PROMOTION_"))}
        tails: dict[str, list[str]] = {}
        for t, w in words.items():
            for i in range(1, len(w)):
                tails.setdefault(" ".join(w[i:]).lower(), []).append(t)
        _english.update({k: table[v[0]] for k, v in tails.items() if len(v) == 1 and len(k) >= 4})
        _english.update({" ".join(w).lower(): table[t] for t, w in words.items() if w})
    return _english


def from_english(text: str) -> str:
    """把没译的英文名换成游戏里的中文；认不出的原样留着。"""
    def one(m: re.Match) -> str:
        k = m[0].lower().replace("’", "'")
        k = _SPELLING.get(k, k)
        return _english_names().get(k.replace("'", "").replace("-", " "), m[0])

    return _LATIN.sub(one, text)


def localize(text: str) -> str:
    """把一句话里手写的译名换成玩家游戏里的叫法。"""
    if not text:
        return text
    if _quoted and "「" in text:
        text = _QUOTE.sub(lambda m: f"「{_quoted.get(m[1], m[1])}」", text)
    if _swap is None:
        return text
    pat, change = _swap
    return pat.sub(lambda m: change.get(m[0], m[0]), text)
