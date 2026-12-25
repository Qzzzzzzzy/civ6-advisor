"""悬浮窗的两个大页面：「路线」（这局怎么赢、走到哪了、差什么）和「百科」（不开 AI 也能查）。

页面只管显示。换路线、开关流派、导出资料库这些事发信号给悬浮窗去做。
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from civ6_advisor import catchup, guide, pace, route, theme
from civ6_advisor.civs import profile_for
from civ6_advisor.game import Situation
from civ6_advisor.kb import get_kb
from civ6_advisor.names import from_english, localize
from civ6_advisor.playstyles import playstyle_for, progress
from civ6_advisor.rules import game_phase
from civ6_advisor.victory import rivals_close, routes
from civ6_advisor.widgets import (
    GoalRow, HexRoad, LinkRow, PaceRow, ProgressRow, add_body, button, clear_layout, hrule, label, scroll_page,
)

# 每条路线，百科里讲收尾的那篇
READ = {"科技": "科技胜利的最后几步", "文化": "旅游和游客怎么算", "外交": "世界议会怎么投", "征服": "怎么打下一座城", "宗教": "宗教战怎么打"}


class _Page(QWidget):
    read = Signal(object)  # 打开百科里的一篇：guide.Article

    def __init__(self):
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 2, 0, 0)
        self.box.setSpacing(6)
        self.area, self.lay = scroll_page()
        self.box.addWidget(self.area, 1)
        self.sit: Situation | None = None

    def add(self, w: QWidget, gap: int = 0) -> None:
        if gap:
            self.lay.addSpacing(gap)
        self.lay.addWidget(w)

    def section(self, text: str, link: str = "", on=None) -> None:
        self.lay.addSpacing(10 if self.lay.count() else 0)
        row = QHBoxLayout()
        row.addWidget(label(text, "section"), 1)
        if link:
            row.addWidget(button(link, "link", on=on), 0, Qt.AlignTop)
        self.lay.addLayout(row)

    def article(self, title: str, note: str = "") -> None:
        a = guide.find(title)
        if a is None:
            return
        row = LinkRow(localize(a.title), note)
        row.clicked.connect(lambda a=a: self.read.emit(a))
        self.lay.addWidget(row)

    def redraw(self) -> None:
        """重画，滚动条留在原来的位置。"""
        bar = self.area.verticalScrollBar()
        pos = bar.value()
        clear_layout(self.lay)
        self.draw()
        self.lay.addStretch()
        QTimer.singleShot(0, lambda: bar.setValue(min(pos, bar.maximum())))

    def draw(self) -> None:
        raise NotImplementedError


# ------------------------------------------------------------------ 路线


class RoadPage(_Page):
    pick = Signal(object)  # 走哪条路线；None = 让军师挑
    style = Signal()  # 开关推荐流派

    def __init__(self):
        super().__init__()
        self.choosing = False  # 正在换路线
        self.peek: int | None = None  # 在看哪一步，None = 现在这一步
        self.open_goal: str | None = None  # 点开的是哪个目标，None = 最该做的那个，"" = 都合上
        self._was: tuple = ()

    def show_sit(self, sit: Situation | None) -> None:
        self.sit = sit
        if sit is not None:
            v = route.view(sit)
            now = (v.route.kind, v.index)
            if now != self._was:  # 换了路线或者走到下一步：回到现在这一步
                self._was, self.peek, self.open_goal = now, None, None
        self.redraw()

    # ---------------- 点击

    def _choose(self):
        self.choosing = not self.choosing
        self.area.verticalScrollBar().setValue(0)
        self.redraw()

    def _pick(self, kind):
        self.choosing = False
        self.pick.emit(kind)
        self.redraw()

    def _peek(self, i: int, now: int):
        self.peek = None if i == now else i
        self.open_goal = None
        self.redraw()

    def _toggle(self, gid: str, is_open: bool):
        self.open_goal = "" if is_open else gid
        self.redraw()

    # ---------------- 画

    def draw(self):
        sit = self.sit
        if sit is None:
            self.add(label("连上游戏后，这里会写清楚这局怎么赢、走到了哪一步、还差什么。", "dim"))
            self.section("先看看")
            self.article("五种赢法，第一局选哪条")
            self.article("打到中期，不知道做什么了")
            return
        v = route.view(sit)
        kind = v.route.kind
        head = QHBoxLayout()
        head.addWidget(label(f"{kind}胜利", "h2"), 1)
        head.addWidget(button("不换了" if self.choosing else "换一条", "link", "看看另外几条路，随时能换", self._choose), 0, Qt.AlignTop)
        self.lay.addLayout(head)
        if self.choosing:
            self._chooser(kind)
            return
        self.add(label(localize(v.route.win), "dim"))
        if sit.route_auto and pace.std_turn(sit) < 80:
            self.add(label("军师先帮你挑了这条。" + localize(route.why_this(sit, kind)), "dim"))
        eta = route.eta_text(sit, v)
        if eta:
            late = v.eta.turn is None or bool(sit.race and sit.race.last_turn and v.eta.turn > sit.race.last_turn)
            self.add(label(eta, "warnbig" if late else "strong"), 3)
        road = HexRoad([s.name for s in v.route.stages], v.index, self.peek if self.peek is not None else v.index)
        road.picked.connect(lambda i, now=v.index: self._peek(i, now))
        self.add(road, 6)
        self._stage(sit, v)
        self._pace(sit)
        self._keys(sit, kind)
        self._race(sit)
        self._playstyle(sit)

    def _chooser(self, now: str):
        sit = self.sit
        best = [k for k, _ in route.fits(sit)]
        self.add(label("前 80 回合五条路做的事差不多，换了也不浪费。换完以后，科技、生产、政策、总督的建议都会跟着变。", "dim"))
        for kind in best + [k for k in route.KINDS if k not in best]:
            r, bad = route.ROUTES[kind], route.why_not(sit, kind)
            box = QFrame()
            box.setObjectName("panel")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(11, 8, 8, 9)
            bl.setSpacing(2)
            top = QHBoxLayout()
            top.setSpacing(8)
            top.addWidget(label(f"{kind}胜利", "strong", wrap=False))
            if kind == best[0]:
                top.addWidget(label("推荐", "new", wrap=False))
            top.addStretch()
            if kind == now:
                top.addWidget(label("正在走", "ok", wrap=False))
            elif not bad:
                top.addWidget(button("走这条", on=lambda k=kind: self._pick(k)))
            bl.addLayout(top)
            bl.addWidget(label(localize(r.win)))
            bl.addWidget(label(bad or localize(route.why_this(sit, kind) if kind == best[0] else r.fit), "warn" if bad else "dim"))
            self.add(box, 4)
        if not sit.route_auto:
            self.lay.addSpacing(4)
            self.lay.addWidget(button("让军师挑", "link", "按你的文明和这局的情况选", lambda: self._pick(None)), 0, Qt.AlignLeft)

    def _stage(self, sit: Situation, v: route.View):
        i = v.index if self.peek is None else self.peek
        now = i == v.index
        st = v.route.stages[i]
        goals = v.goals if now else route.stages(sit, v.route.kind)[1][i]
        self.section(v.step if now else f"第 {i + 1} 步，{'已经走过了' if i < v.index else '还没到'}",
                     "" if now else "回到现在", lambda: self._peek(v.index, v.index))
        self.add(label(st.name, "h2"))
        self.add(label(localize(st.why), "dim"))
        nxt = v.next if now else None
        opened = self.open_goal if self.open_goal is not None else (nxt.goal.id if nxt else "")
        self.lay.addSpacing(3)
        if nxt:  # 最该做的那件永远排在最上面，不管它是这一步的还是前面落下的
            self.add(label("现在最该做", "section"), 3)
            self._goal(nxt, opened, True)
            self.add(label("这一步要做到的", "section"), 5)
        elif now and goals:
            self.add(label("这一步都做到了，照这样继续就行。", "good"), 3)
        for s in goals:
            if s is not nxt:
                self._goal(s, opened, False)
        owed = [s for s in v.owed if s is not nxt] if now else []
        if owed:
            self.add(label("前面落下的，现在补也值得", "section"), 5)
            for s in owed:
                self._goal(s, opened, False)
        if st.skip and now:
            self.add(label("先不用管：" + localize(st.skip), "dim"), 4)
        a = guide.find(READ[v.route.kind])
        if a and i >= 2:
            self.lay.addWidget(button(f"细看：{a.title}", "link", on=lambda: self.read.emit(a)), 0, Qt.AlignLeft)

    def _goal(self, s: route.GoalState, opened: str, is_next: bool):
        s.text, s.extra = localize(s.text), localize(s.extra)
        is_open = s.goal.id == opened
        row = GoalRow(s, is_open, is_next)
        row.clicked.connect(lambda gid=s.goal.id, o=is_open: self._toggle(gid, o))
        self.lay.addWidget(row)

    def _pace(self, sit: Situation):
        self.section("跟不跟得上")
        for g in pace.gauges(sit):
            self.lay.addWidget(PaceRow(g))
            if g.slow and (why := catchup.reasons(sit, g.key)):
                row = QHBoxLayout()
                row.setContentsMargins(round(30 * theme.scale) + 14, 0, 0, 5)
                row.addWidget(label(localize("；".join(why)) + "。", "dim"))
                self.lay.addLayout(row)
        self.add(label("竖线是「一般这时候有多少」。照着它走，标准速度大约第 350 回合能赢；高手快得多，不用和他们比。", "faint"))

    def _keys(self, sit: Situation, kind: str):
        ks = route.next_keys(sit, kind)
        if not ks:
            return
        self.section("接下来的关键科技和市政")
        for k in sorted(ks, key=lambda k: k.turns or 999):
            row = QHBoxLayout()
            row.setContentsMargins(6, 1, 0, 1)
            row.setSpacing(10)
            row.addWidget(label(f"<b>{html.escape(localize(k.name))}</b><span style='color:{theme.DIM}'>　{html.escape(localize(k.use))}</span>", rich=True), 1)
            when = f"约 {k.turns} 回合" if k.turns else "未来时代" if k.vague else f"还差 {k.steps} 项"
            row.addWidget(label(when, "dim", wrap=False), 0, Qt.AlignTop)
            self.lay.addLayout(row)

    def _race(self, sit: Situation):
        rs = routes(sit)
        if not rs:
            return
        self.section("五条路各走到哪了")
        for r in rs:
            self.lay.addWidget(ProgressRow(r.kind, r.pct, localize(r.state), best=r.kind == sit.route))
        for name, kind, pct, how in rivals_close(sit)[:3]:
            self.add(label(f"小心{name}：{kind}胜利已经走到 {pct:.0f}%", "warnbig"), 4)
            self.add(label(localize(how) + "。", "dim"))

    def _playstyle(self, sit: Situation):
        ps = playstyle_for(sit.civ.civ_type) if sit.civ else None
        if not ps:
            return
        on = sit.playstyle == ps.id
        self.section(f"{sit.civ.civ_name}的推荐流派")
        self.add(label(f"{ps.name}（目标：{ps.goal}胜利）", "strong"))
        self.add(label(localize(ps.pitch), "dim"))
        if on:
            pr = progress(ps, sit)
            for why in pr.broken:
                self.add(label(localize(why), "warn"))
            self.add(label(f"里程碑 {len(pr.done)}/{len(ps.steps)}", "dim"))
            for s in ps.steps:
                body = html.escape(localize(s.text))
                if s in pr.done:
                    txt = f"<span style='color:{theme.GOOD}'>✓</span> <span style='color:{theme.FAINT}'>{body}</span>"
                else:
                    late = s in pr.late
                    by = f"<span style='color:{theme.WARN if late else theme.FAINT}'>　{'已过' if late else '约'}第 {s.by} 回合</span>" if s.by else ""
                    txt = f"<span style='color:{theme.FAINT}'>○</span> " + (f"<b>{body}</b>" if s is pr.next else body) + by
                self.add(label(txt, rich=True))
            if ps.avoid:
                self.add(label("别做：" + localize("；".join(ps.avoid)), "dim"))
        self.lay.addSpacing(2)
        self.lay.addWidget(button("不按这个流派了" if on else "按这个流派给我建议", tip=ps.describe(), on=self.style.emit), 0, Qt.AlignLeft)


# ------------------------------------------------------------------ 百科


class GuidePage(_Page):
    want_data = Signal()  # 从游戏里导出单位、建筑这些的说明
    left = Signal()  # 退到最外层了

    def __init__(self, classroom=None):
        super().__init__()
        self.classroom = classroom
        self.trail: list = []  # 走过的地方：栏目名（str）或文章，最后一个是现在看的
        self.connected = False  # 连着游戏才能导出
        self.query = QLineEdit()
        self.query.setPlaceholderText("搜一搜，比如「住房不够」「国家公园」")
        self.box.insertWidget(0, self.query)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(180)
        self._wait.timeout.connect(self._search)
        self.query.textChanged.connect(lambda _: self._wait.start())
        self.read.connect(self.open)
        self.redraw()

    def show_sit(self, sit: Situation | None) -> None:
        self.sit = sit
        if not self.trail and not self.query.text().strip():  # 正在看文章时别把它刷掉
            self.redraw()

    # ---------------- 翻页

    def _go(self):
        self.area.verticalScrollBar().setValue(0)
        self.redraw()

    def open(self, what) -> None:
        """打开一栏或一篇。"""
        self.trail.append(what)
        self._go()

    def back(self):
        if self.trail:
            self.trail.pop()
        self._go()
        if not self.trail:
            self.left.emit()

    def home(self):
        self.trail.clear()
        self.query.clear()
        self._go()

    def _search(self):
        self.trail.clear()
        self._go()

    # ---------------- 画

    def draw(self):
        if self.trail:
            now = self.trail[-1]
            self.lay.addWidget(button("‹ 返回", "link", on=self.back), 0, Qt.AlignLeft)
            if isinstance(now, str):
                self._shelf(now)
            else:
                self._article(now)
        elif self.query.text().strip():
            self._results(self.query.text().strip())
        else:
            self._home()

    def _rows(self, items: list, note: bool = False, summary: bool = False):
        for a in items:
            row = LinkRow(localize(a.title), a.shelf if note else "", localize(guide.plain(a.text)) if summary else "")
            row.clicked.connect(lambda a=a: self.read.emit(a))
            self.lay.addWidget(row)

    def _home(self):
        shelves = dict(guide.shelves())
        self.section(guide.START)
        self._rows(shelves.pop(guide.START, []))
        if self.sit is not None and self.sit.civ:
            self.section("你的文明")
            row = LinkRow(f"{self.sit.civ.civ_name}，{self.sit.civ.leader_name}", "能力和打法")
            row.clicked.connect(lambda: self.open("civ"))
            self.lay.addWidget(row)
        lessons, deep = shelves.pop(guide.LESSONS_SHELF, []), shelves.pop(guide.DEEP, [])
        self.section("常见问题")
        for name, items in shelves.items():
            self._shelf_row(name, f"{len(items)} 篇")
        self.section("还有")
        seen = self.classroom.progress[0] if self.classroom else 0
        self._shelf_row(guide.LESSONS_SHELF, f"讲过 {seen} 课，共 {len(lessons)} 课")
        self._shelf_row(guide.DEEP, f"{len(deep)} 篇")
        if not get_kb().has_game_data:
            box = QFrame()
            box.setObjectName("panel")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(11, 9, 9, 9)
            bl.addWidget(label("想查单位、建筑、政策卡的游戏原文？从你的游戏里读一份，第一次大约半分钟。" if self.connected
                               else "连上游戏后，还能把单位、建筑、政策卡的原文读进来，一起搜。", "dim"), 1)
            if self.connected:
                bl.addWidget(button("读一份", on=self.want_data.emit), 0, Qt.AlignVCenter)
            self.add(box, 10)

    def _shelf_row(self, name: str, note: str):
        row = LinkRow(name, note)
        row.clicked.connect(lambda: self.open(name))
        self.lay.addWidget(row)

    def _shelf(self, name: str):
        if name == "civ":
            self._civ()
            return
        self.add(label(name, "h2"))
        items = dict(guide.shelves()).get(name, [])
        if name == guide.LESSONS_SHELF and self.classroom:
            from civ6_advisor.teach import LESSONS

            self.add(label("第一次遇到某个概念时，军师会在「本回合」里讲一课。没遇到的也可以先看。", "dim"))
            seen = {x.title for x in LESSONS if x.id in self.classroom.seen}
            for a in items:
                row = LinkRow(a.title, "讲过" if a.title in seen else "")
                row.clicked.connect(lambda a=a: self.read.emit(a))
                self.lay.addWidget(row)
            return
        self._rows(items)

    def _article(self, a: guide.Article):
        self.add(label(localize(a.title), "h2"), 2)
        self.lay.addSpacing(4)
        add_body(self.lay, localize(a.text))
        more = [x for t in a.more if (x := guide.find(t))]
        if a.shelf == guide.LESSONS_SHELF:
            from civ6_advisor.teach import LESSONS

            more = [x for t in LESSONS if t.title == a.title and (x := guide.find(t.more))]
        if more:
            self.section("接着看")
            self._rows(more)

    def _results(self, q: str):
        found = guide.search(q)
        if not found:
            self.section(f"没找到「{q}」", "清空", self.home)
            self.add(label("换个短一点的词试试，比如把「怎么让城市长人口」写成「人口」。", "dim"))
            self.section("也许有用")
            self._rows([a for a in guide.articles() if a.shelf == guide.START][:4])
            return
        self.section(f"找到 {len(found)} 条", "清空", self.home)
        self._rows(found, note=True, summary=True)

    def _civ(self):
        sit = self.sit
        c = sit.civ
        prof, phase = profile_for(c.civ_type, c.leader_type), game_phase(sit)
        self.add(label(f"{prof.name if prof else c.civ_name}，{c.leader_name}", "h2"))
        if prof:
            rel = {"必需": "，要抢宗教", "不能": "，不能创立宗教", "保底": "，一定能拿到宗教"}.get(prof.religion, "")
            self.add(label(f"适合走{'、'.join(prof.focus[:3])}{rel}；前期目标约 {prof.expand} 座城", "dim"))
            self.section(f"{phase}重点")
            self.add(label(localize(prof.phase_tip(phase))))
            if prof.leader:
                self.add(label(localize(prof.leader.tip), "dim"))
        else:
            self.add(label("攻略库还没收录这个文明，可以打开 AI 军师，让它按能力原文分析。", "dim"))
        if c.abilities:
            self.section("文明能力（游戏原文）")
            kind = {"CIV": "文明", "LEADER": "领袖", "UNIT": "单位", "BUILDING": "建筑", "DISTRICT": "区域", "IMPROVEMENT": "改良"}
            for a in c.abilities:
                self.add(label(f"<b>{html.escape(a.name)}</b><span style='color:{theme.FAINT}'>　{kind.get(a.source, '')}</span>", rich=True), 4)
                self.add(label(a.desc, "dim"))
        full = next((e for e in get_kb().entries if e.type == "GUIDE_" + c.civ_type and c.civ_type in get_kb().civ_docs), None)
        if full:
            self.lay.addWidget(hrule())
            doc = get_kb().civ_docs[c.civ_type]
            for name in ("特色怎么用", "关键时机", "各胜利路线", "弱点与注意"):
                body = doc.section(name)
                if body:
                    self.section(name)
                    add_body(self.lay, localize(from_english(body)))
