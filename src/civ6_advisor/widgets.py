"""悬浮窗用的小部件：六边形徽章、建议行、科技市政进度、城市行。"""

from __future__ import annotations

import html
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from civ6_advisor import theme
from civ6_advisor.game import Situation
from civ6_advisor.geo import KIND_COLOR, Plot, describe_sit
from civ6_advisor.research import TrackState
from civ6_advisor.rules import Finding, Priority

DRAG_THRESHOLD = 5


# ------------------------------------------------------------------ 拖动 / 点击


class DragMixin:
    """让子控件也能拖动整个悬浮窗：移动超过阈值算拖动，否则算点击。"""

    def _drag_press(self, e):
        self._press_global = e.globalPosition().toPoint()
        self._dragging = False

    def _drag_move(self, e) -> bool:
        if getattr(self, "_press_global", None) is None:
            return False
        delta = e.globalPosition().toPoint() - self._press_global
        if not self._dragging and delta.manhattanLength() > DRAG_THRESHOLD:
            self._dragging = True
            self._win_origin = self.window().pos()
        if self._dragging:
            self.window().move(self._win_origin + delta)
        return self._dragging

    def _drag_release(self) -> bool:
        """返回 True 表示这次是点击（没拖动）。"""
        was_click = getattr(self, "_press_global", None) is not None and not self._dragging
        self._press_global = None
        self._dragging = False
        return was_click


class ClickFrame(QFrame, DragMixin):
    clicked = Signal()

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.setCursor(Qt.PointingHandCursor)
        self._press_global = None
        self._dragging = False

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_press(e)

    def mouseMoveEvent(self, e):
        self._drag_move(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drag_release():
            self.clicked.emit()


# ------------------------------------------------------------------ 基础


def label(text: str = "", name: str = "", rich: bool = False, wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.RichText if rich else Qt.PlainText)
    lab.setAttribute(Qt.WA_TransparentForMouseEvents)  # 鼠标事件落到外层，方便拖动/点击
    return lab


def button(text: str, name: str = "", tip: str = "", on=None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    if on:
        b.clicked.connect(lambda *_: on())
    return b


class Check(QCheckBox):
    """勾选框：系统自带的在深色半透明窗口上太亮，自己画。"""

    def __init__(self, text: str):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self.text()) + fm.height() + 12, fm.height() + 6)

    minimumSizeHint = sizeHint

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.fontMetrics().height() * 0.82
        box = QRectF(1, (self.height() - s) / 2, s, s)
        on = self.isChecked()
        p.setPen(QPen(QColor(theme.BRASS if on or self.hasFocus() or self.underMouse() else theme.FAINT), 1.3))
        p.setBrush(QColor(theme.BRASS) if on else Qt.NoBrush)
        p.drawRoundedRect(box, 3, 3)
        if on:
            p.setPen(QPen(QColor(theme.GROUND), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(box.x() + s * a, box.y() + s * b) for a, b in ((.24, .52), (.43, .70), (.76, .32))]))
        p.setPen(QColor(theme.TEXT))
        p.drawText(self.rect().adjusted(int(s) + 10, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.text())


def hrule() -> QFrame:
    f = QFrame()
    f.setObjectName("rule")
    return f


def clear_layout(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        if it.widget():
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout():
            clear_layout(it.layout())


class ElideLabel(QLabel):
    """只占一行，放不下就用省略号。"""

    def __init__(self, text: str, name: str = ""):
        super().__init__(text)
        if name:
            self.setObjectName(name)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def minimumSizeHint(self):
        return QSize(30, super().minimumSizeHint().height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()))


CATEGORY_CHAR = {"军事": "军", "城市": "城", "经济": "金", "科技文化": "科", "单位": "兵", "外交": "交", "宗教": "教",
                 "时代": "时", "大人物": "伟", "通知": "!", "流派": "派"}


def hexagon(r: QRectF) -> QPolygonF:
    c, rad = r.center(), min(r.width() / math.sqrt(3), r.height() / 2)
    return QPolygonF([QPointF(c.x() + rad * math.sin(math.radians(60 * i)), c.y() - rad * math.cos(math.radians(60 * i)))
                      for i in range(6)])


class HexBadge(QWidget):
    """文明6 的格子形状：颜色 = 紧急程度，字 = 哪方面的事。提示级只画边框。"""

    def __init__(self, text: str, priority: int, size: int = 26):
        super().__init__()
        size = round(size * theme.scale)
        self.text, self.priority = text, priority
        self.setFixedSize(size, size + 2)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(theme.PRIORITY[self.priority])
        solid = self.priority < 3
        p.setPen(Qt.NoPen if solid else QPen(col, 1.3))
        p.setBrush(col if solid else Qt.NoBrush)
        p.drawPolygon(hexagon(QRectF(self.rect()).adjusted(1, 1, -1, -1)))
        f = QFont(self.font())
        f.setPixelSize(round(self.width() * 0.5))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.GROUND) if solid else col)
        p.drawText(self.rect(), Qt.AlignCenter, self.text)


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.GROUND))
    p.setPen(QPen(QColor(theme.BRASS), 3))
    p.drawPolygon(hexagon(QRectF(2, 2, 60, 60)))
    f = QFont()
    f.setPixelSize(32)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(theme.BRASS))
    p.drawText(QRectF(0, 0, 64, 63), Qt.AlignCenter, "军")
    p.end()
    return QIcon(pm)


def plots_html(sit: Situation, plots: list[Plot], limit: int = 4) -> str:
    out = []
    for p in plots[:limit]:
        where = describe_sit(sit, p.x, p.y)
        name = p.label or p.kind
        text = name if where == name else f"{name}（{where}）"
        out.append(f"<span style='color:{KIND_COLOR.get(p.kind, theme.DIM)}'>■</span> {html.escape(text)}")
    more = f"　另有 {len(plots) - limit} 处" if len(plots) > limit else ""
    return "&nbsp;&nbsp; ".join(out) + more


# ------------------------------------------------------------------ 建议


class AdviceRow(ClickFrame):
    """一条建议。收起时两行：什么事、怎么做；点开看原因、位置和按钮。"""

    locate = Signal(object)  # list[Plot]
    done = Signal(object)
    snooze = Signal(object)

    def __init__(self, f: Finding, sit: Situation, is_open: bool = False, is_new: bool = False):
        super().__init__("row")
        self.finding = f
        self.setProperty("open", is_open)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(9)
        badge = HexBadge(CATEGORY_CHAR.get(f.category, f.category[:1]), int(f.priority))
        lay.addWidget(badge, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        lay.addLayout(col, 1)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label(f.title, "strong") if is_open else ElideLabel(f.title, "strong"), 1)
        if is_new:
            head.addWidget(label("新", "new", wrap=False), 0, Qt.AlignTop)
        if f.plots:
            head.addWidget(button("看位置", "link", "把游戏镜头移过去", lambda: self.locate.emit(list(f.plots))), 0, Qt.AlignTop)
        col.addLayout(head)
        todo = f.action or f.detail
        if not is_open:
            col.addWidget(ElideLabel(todo.replace("\n", " "), "dim"))
            return
        col.addWidget(label(todo))
        if f.action and f.detail:
            col.addSpacing(2)
            col.addWidget(label(f.detail, "dim"))
        if f.plots:
            col.addWidget(label(plots_html(sit, f.plots), "faint", rich=True))
        acts = QHBoxLayout()
        acts.setSpacing(6)
        acts.setContentsMargins(0, 4, 0, 0)
        acts.addWidget(button("处理好了", tip="这回合不再显示；下回合问题还在的话会再提醒", on=lambda: self.done.emit(f)))
        if f.priority != Priority.URGENT:
            acts.addWidget(button("先别提", tip="10 回合内不再提这件事", on=lambda: self.snooze.emit(f)))
        acts.addStretch()
        col.addLayout(acts)


# ------------------------------------------------------------------ 科技 / 市政


class TrackStrip(QWidget):
    """一条研究线：名字、回合数、细进度条。没选时标橙。"""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label(kind, "dim", wrap=False))
        self.name = ElideLabel("", "strong")
        top.addWidget(self.name, 1)
        self.turns = label("", "dim", wrap=False)
        top.addWidget(self.turns)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        if kind == "市政":
            self.bar.setObjectName("culture")
        lay.addWidget(self.bar)
        self.next = ElideLabel("", "faint")
        lay.addWidget(self.next)

    def show_track(self, t: TrackState | None):
        self.setVisible(t is not None)
        if t is None:
            return
        cur = t.current
        self.name.setObjectName("strong" if cur else "warnbig")
        self.name.style().unpolish(self.name)
        self.name.style().polish(self.name)
        self.name.setText(cur.name if cur else "还没选")
        n = (t.current_turns or cur.turns) if cur else 0
        self.turns.setText(f"{n} 回合" if n and n > 0 else "")
        self.bar.setValue(max(0, min(100, cur.progress)) if cur else 0)
        top = t.picks[0] if t.picks else None
        self.next.setText((("接着 " if cur else "推荐 ") + top.name) if top else "")
        tip = []
        if top:
            tip = [f"{'之后' if cur else '现在'}推荐：{top.name}"] + [f"· {r}" for r in top.reasons]
            if top.boost_desc and not top.boosted:
                tip.append(f"{'尤里卡' if t.kind == '科技' else '鼓舞'}条件：{top.boost_desc}")
            if len(t.picks) > 1:
                tip.append("备选：" + "、".join(p.name for p in t.picks[1:3]))
        self.setToolTip("\n".join(tip))


class ProgressRow(QWidget):
    """名字 + 进度条 + 一句说明（胜利进度用）。"""

    def __init__(self, name: str, pct: float, text: str, best: bool = False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(8)
        n = label(name, "strong" if best else "dim", wrap=False)
        n.setFixedWidth(round(30 * theme.scale))
        lay.addWidget(n)
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setRange(0, 100)
        bar.setValue(round(pct))
        bar.setFixedWidth(round(90 * theme.scale))
        if best:
            bar.setObjectName("best")
        lay.addWidget(bar)
        lay.addWidget(ElideLabel(text, "dim"), 1)


# ------------------------------------------------------------------ 城市


class CityRow(ClickFrame):
    """一座城：在造什么、人口住房、宜居度；空闲时直接列出推荐。点一下镜头跳过去。"""

    def __init__(self, r):
        super().__init__("row")
        self.setToolTip("点击：把游戏镜头移到这座城")
        c = r.city
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(label(c.name, "strong", wrap=False))
        if r.is_capital:
            top.addWidget(label("首都", "faint", wrap=False))
        top.addStretch()
        if r.idle:
            top.addWidget(label("空闲", "warnbig", wrap=False))
        else:
            top.addWidget(label(r.building + (f"  {r.turns_left} 回合" if r.turns_left and r.turns_left > 0 else ""), wrap=False))
        lay.addLayout(top)

        def stat(text, bad):
            return f"<span style='color:{theme.WARN if bad else theme.DIM}'>{text}</span>"

        parts = [stat(f"人口 {c.population}/{c.housing:.0f}", bool(c.housing) and c.population >= c.housing),
                 stat(f"宜居 {c.amenities:+d}" if c.amenities else "宜居 0", c.amenities < 0),
                 stat(f"生产力 {c.production:.0f}", False)]
        if c.loyalty_per_turn < 0:
            parts.append(stat(f"忠诚 {c.loyalty:.0f}（{c.loyalty_per_turn:+.0f}/回合）", True))
        lay.addWidget(label("&nbsp;&nbsp;&nbsp; ".join(parts), "dim", rich=True))
        if r.bought:
            from civ6_advisor.names import production_cn

            lay.addWidget(label(f"<b style='color:{theme.BRASS}'>花 {r.bought[1].gold_cost} 金买{html.escape(production_cn(r.bought[1].item_name))}</b>"
                                f"<span style='color:{theme.DIM}'>：{html.escape(r.bought[3])}</span>", rich=True))
        for i, p in enumerate(r.picks[:3]):
            t = f"（{p.turns} 回合）" if p.turns > 0 else ""
            why = f"：{html.escape(p.reasons[0])}" if p.reasons else ""
            head = f"<b style='color:{theme.BRASS}'>{'锤子' if r.bought else ''}造{html.escape(p.name)}</b>" if i == 0 else f"或 {html.escape(p.name)}"
            lay.addWidget(label(f"{head}{t}<span style='color:{theme.DIM}'>{why}</span>", "" if i == 0 else "dim", rich=True))


def rounded(rect, radius: float = 9) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    return path
