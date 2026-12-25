"""百科：不开 AI 也能查。

内容分四种，都随软件打包：
  - 第一次玩      knowledge/primer/*.md，一个文件一篇
  - 常见问题      knowledge/faq/*.md，一个文件一类，每个「## 」是一问一答
  - 小课堂        teach.py 里的短课，讲过没讲过都能回头翻
  - 攻略细讲      knowledge/strategy.md 和 topics/，给 AI 用的那份资料，人也能看
玩家从游戏里导出过资料库的话，还能查到单位、建筑、政策的游戏原文。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from civ6_advisor.kb import KIND_CN, clean_query, get_kb

START, LESSONS_SHELF, DEEP = "第一次玩", "小课堂", "攻略细讲"


@dataclass(frozen=True)
class Article:
    title: str
    text: str
    shelf: str  # 在哪一栏
    tags: tuple[str, ...] = ()
    more: tuple[str, ...] = ()  # 接着看：别的文章的标题


def _head(lines: list[str]) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """把开头的「标签：」「接着看：」两行摘出来，剩下的是正文。"""
    tags, more, body = (), (), []
    for ln in lines:
        if ln.startswith("标签："):
            tags = tuple(t.strip() for t in re.split("[,，]", ln[3:]) if t.strip())
        elif ln.startswith("接着看："):
            more = tuple(t.strip() for t in ln[4:].split("、") if t.strip())
        else:
            body.append(ln)
    return tags, more, "\n".join(body).strip()


def _files(folder: str) -> list[str]:
    d = resources.files("civ6_advisor").joinpath("knowledge", folder)
    if not d.is_dir():
        return []
    return [f.read_text(encoding="utf-8") for f in sorted(d.iterdir(), key=lambda f: f.name) if f.name.endswith(".md")]


def parse_primer(text: str) -> Article:
    lines = text.strip().splitlines()
    tags, more, body = _head(lines[1:])
    return Article(lines[0].lstrip("# ").strip(), body, START, tags, more)


def parse_faq(text: str) -> list[Article]:
    shelf = text.strip().splitlines()[0].lstrip("# ").strip()
    out = []
    for block in re.split(r"\n(?=## )", text):
        if block.startswith("## "):
            lines = block.strip().splitlines()
            tags, more, body = _head(lines[1:])
            out.append(Article(lines[0][3:].strip(), body, shelf, tags, more))
    return out


@lru_cache(maxsize=1)
def articles() -> tuple[Article, ...]:
    """入门、常见问题、小课堂，按栏目排好。"""
    from civ6_advisor.teach import LESSONS

    out = [parse_primer(t) for t in _files("primer")]
    for t in _files("faq"):
        out += parse_faq(t)
    out += [Article(x.title, x.text, LESSONS_SHELF) for x in LESSONS]
    return tuple(out)


def deep() -> list[Article]:
    """攻略细讲：给 AI 用的攻略段落。"""
    return [Article(e.name, e.desc, DEEP, tuple(sorted(e.tags))) for e in get_kb().entries
            if e.kind == "GUIDE" and not e.type.startswith("PLAYSTYLE_")]


def shelves() -> list[tuple[str, list[Article]]]:
    """每一栏和里面的文章，按出场顺序。"""
    out: dict[str, list[Article]] = {}
    for a in (*articles(), *deep()):
        out.setdefault(a.shelf, []).append(a)
    return list(out.items())


def find(title: str) -> Article | None:
    return next((a for a in articles() if a.title == title), None)


# ------------------------------------------------------------------ 查


def _grams(s: str) -> set[str]:
    s = re.sub(r"[^\w]+", "", s.lower())
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s} if s else set()


@lru_cache(maxsize=None)
def _index(a: Article) -> tuple[set[str], set[str], set[str]]:
    return _grams(a.title), {g for t in a.tags for g in _grams(t)}, _grams(a.text)


def _score(a: Article, q: str, terms: list[str]) -> float:
    title, tags = a.title.lower(), [t.lower() for t in a.tags]
    s = 60.0 if q in title else 0.0
    s += 50 if q in tags else 25 if any(len(t) >= 2 and (t in q or q in t) for t in tags) else 0
    for t in terms:
        s += (20 if t in title else 0) + (15 if any(t in g for g in tags) else 0) + (6 if t in a.text.lower() else 0)
    qg = _grams(q)
    if qg:
        gt, gg, gb = _index(a)
        s += (35 * len(qg & gt) + 25 * len(qg & gg) + 12 * len(qg & gb)) / len(qg)
    return s * {START: 1.05, LESSONS_SHELF: 0.8, DEEP: 0.7}.get(a.shelf, 1.0)


def search(query: str, k: int = 12) -> list[Article]:
    """按关键词找。先是写给新手的问答，再是游戏里的词条（导出过资料库才有）和文明攻略。"""
    q = re.sub(r"\s+", " ", clean_query(query).lower()).strip()
    if not q:
        return []
    terms = [t for t in q.split(" ") if t]
    q = "".join(terms)
    scored = sorted(((_score(a, q, terms), i, a) for i, a in enumerate((*articles(), *deep()))), key=lambda x: (-x[0], x[1]))
    floor = max(9.0, 0.22 * scored[0][0]) if scored else 0
    out = [a for s, _, a in scored if s >= floor][:k]
    kb = get_kb()
    words = []
    for e in kb.search(query, k=6, kinds=set(KIND_CN) - {"GUIDE", "FAQ"}):
        name = e.name.lower()
        if q in name or name in q:  # 词条只收名字对得上的，不凑数
            words.append(Article(e.name, kb.render(e, 1500), KIND_CN.get(e.kind, e.kind)))
    return words[:2] + out + words[2:] if words and words[0].title.lower() == q else out + words


# ------------------------------------------------------------------ 从一条建议跳到讲它的那篇

ABOUT: tuple[tuple[str, str], ...] = (  # 建议的标题或做法里有这些字 → 哪篇文章；先匹配到的算
    ("回合上限", "到最后一回合还没人赢怎么算"),
    ("小结", "怎么看自己能不能赢"),
    ("外交胜利已经|文化胜利已经|科技胜利已经|宗教胜利已经", "别人快赢了怎么拦"),
    ("飞船在路上|激光站|远征出发前", "飞船飞得太慢怎么办"),
    ("宇航中心|太空项目", "科技胜利的最后几步"),
    ("世界议会", "世界议会怎么投"),
    ("外交支持", "外交支持有什么用"),
    ("开放边境|通商路|信仰攒了", "旅游和游客怎么算"),
    ("还没信你宗教", "宗教战怎么打"),
    ("首都.*格|下一个目标", "怎么打下一座城"),
    ("待落城|城址", "下一座城落在哪"),
    ("集结军队|宣战|军力", "突然有人向我宣战"),
    ("残血|白打|附近有敌军", "怎么守住一座城"),
    ("买得起升级|可以升级", "兵怎么升级"),
    ("忠诚度", "忠诚度在掉怎么办"),
    ("宜居度", "宜居度是负的怎么办"),
    ("住房", "住房不够怎么办"),
    ("在饿死|停止成长", "城市不长人口了怎么办"),
    ("总督", "总督先用谁"),
    ("使者", "城邦怎么用"),
    ("万神殿", "万神殿选哪个"),
    ("创立宗教|大预言家|宗教名额", "怎么创立宗教"),
    ("政体", "政体选哪个"),
    ("政策|换卡|插", "政策卡怎么选"),
    ("尤里卡|鼓舞", "尤里卡和鼓舞是什么"),
    ("着力点|黄金时代|黑暗时代|时代分", "时代分怎么拿"),
    ("商路|商人", "商人怎么用"),
    ("金币", "金币该花在哪"),
    ("奢侈品|交易", "怎么和 AI 做交易"),
    ("铁|硝石|石油|战略资源", "铁、石油这些战略资源不够"),
    ("掠夺", "区域或建筑被掠夺了怎么修"),
    ("打折", "区域为什么越来越贵"),
    ("奇观", "奇观要不要造"),
    ("蛮族", "蛮族老来骚扰怎么办"),
    ("守", "怎么守住一座城"),
    ("攻城|城墙", "怎么打下一座城"),
    ("晋升", "晋升选什么"),
    ("伟人|大科学家|大工程师|大商人|大将军|大作家|大艺术家", "伟人怎么拿、怎么用"),
    ("开拓者|扩张|城市数|建城", "要建几座城才够"),
    ("建造者", "前 50 回合照着做"),
    ("没有在生产|空闲", "一座城没东西可造了"),
    ("没有在研究|没有在推进", "科技树先点哪边"),
)
_ABOUT = tuple((re.compile(pat), title) for pat, title in ABOUT)


def about(f) -> Article | None:
    """讲这条建议的那篇文章：先看标题，标题里没有再看怎么做。"""
    for text in (f.title, f.action):
        for pat, title in _ABOUT:
            if text and pat.search(text):
                return find(title)
    return None


# ------------------------------------------------------------------ 正文排版


def blocks(text: str) -> list[tuple[str, str]]:
    """正文拆成一段一段：[(h 小标题 / li 一条 / n 带编号的一条 / p 段落, 文字)]。"""
    out: list[tuple[str, str]] = []
    fresh = True
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            fresh = True
            continue
        if s.startswith("#"):
            out.append(("h", s.lstrip("# ")))
        elif s.startswith("- "):
            out.append(("li", s[2:]))
        elif m := re.match(r"(\d+)\. ", s):
            out.append(("n", f"{m[1]}|{s[m.end():]}"))
        elif out and not fresh and out[-1][0] in ("p", "li"):  # 同一段换了行
            out[-1] = (out[-1][0], out[-1][1] + s)
        else:
            out.append(("p", s))
        fresh = False
    return out


def plain(text: str) -> str:
    """去掉加粗和小标题的记号，列表里显示一行摘要用。"""
    return re.sub(r"\*\*|^#+ |^- ", "", text, flags=re.M).replace("\n", " ").strip()
