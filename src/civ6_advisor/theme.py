"""界面的颜色、字号和样式表。悬浮窗和启动器共用，改配色只改这里。

底色用文明6 界面那种偏蓝绿的深色；黄铜色只给「能点的东西」；
科技蓝、文化紫沿用游戏里产出图标的颜色；红、橙、黄只表示紧急程度。
"""

from __future__ import annotations

GROUND = "#13212a"
RAISED = "#1d303b"
LINE = "#35505d"
TEXT = "#f3f0e7"
DIM = "#b3c1c7"  # 次要文字：在底色上对比度约 9:1，压在游戏画面上也看得清
FAINT = "#8ea1aa"
BRASS = "#e6bd6a"
SCIENCE = "#74c1f5"
CULTURE = "#cf9bee"
GOOD = "#8fd6a0"
WARN = "#ff9d6b"

PRIORITY = {0: "#ff7566", 1: "#f5ab4b", 2: "#e4d383", 3: "#8ea1aa"}

SCALES = {"小": 0.9, "标准": 1.0, "大": 1.15, "特大": 1.3}
scale = 1.0  # 当前字号倍率，自己画的部件（徽章、勾选框）用


def set_scale(name: str) -> str:
    """切换字号，返回对应的样式表。"""
    global scale
    scale = SCALES.get(name, 1.0)
    return qss(scale)


def qss(scale: float = 1.0) -> str:
    def px(n: float) -> str:
        return f"{max(10, round(n * scale))}px"

    return f"""
QWidget {{ color: {TEXT}; font-size: {px(13)}; }}
QLabel {{ background: transparent; }}
QLabel#turn {{ font-size: {px(19)}; font-weight: bold; }}
QLabel#h2 {{ font-size: {px(15)}; font-weight: bold; }}
QLabel#strong {{ font-weight: bold; }}
QLabel#dim {{ color: {DIM}; font-size: {px(12)}; }}
QLabel#faint {{ color: {FAINT}; font-size: {px(11)}; }}
QLabel#section {{ color: {DIM}; font-size: {px(12)}; font-weight: bold; }}
QLabel#good {{ color: {GOOD}; }}
QLabel#ok {{ color: {GOOD}; font-size: {px(12)}; }}
QLabel#hexnow {{ color: {TEXT}; font-size: {px(11)}; font-weight: bold; }}
QLabel#warn {{ color: {WARN}; font-size: {px(12)}; }}
QLabel#warnbig {{ color: {WARN}; font-weight: bold; }}
QLabel#new {{ color: {GROUND}; background: {BRASS}; border-radius: 3px; padding: 0 4px; font-size: {px(10)}; font-weight: bold; }}

QPushButton {{ background: transparent; border: 1px solid {LINE}; border-radius: 4px; padding: 3px 9px; color: {TEXT}; font-size: {px(12)}; }}
QPushButton:hover {{ background: {LINE}; }}
QPushButton:pressed {{ background: {GROUND}; }}
QPushButton:focus {{ border-color: {BRASS}; }}
QPushButton:checked {{ background: {BRASS}; border-color: {BRASS}; color: {GROUND}; font-weight: bold; }}
QPushButton#plain {{ border: none; padding: 3px 7px; color: {DIM}; }}
QPushButton#plain:hover {{ color: {TEXT}; background: {LINE}; }}
QPushButton#plain::menu-indicator {{ image: none; width: 0; }}
QPushButton#link {{ border: none; padding: 1px 2px; color: {BRASS}; }}
QPushButton#link:hover {{ background: transparent; color: {TEXT}; }}
QPushButton#tab {{ border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 5px 2px; margin-right: 12px; color: {DIM}; font-size: {px(13)}; }}
QPushButton#tab:hover {{ background: transparent; color: {TEXT}; }}
QPushButton#tab:checked {{ background: transparent; color: {TEXT}; border-bottom-color: {BRASS}; }}
QPushButton#primary {{ background: {BRASS}; border-color: {BRASS}; color: {GROUND}; font-weight: bold; font-size: {px(15)}; padding: 11px; }}
QPushButton#primary:hover {{ background: #f2d08a; }}
QPushButton:disabled {{ color: {FAINT}; border-color: {RAISED}; }}

QFrame#rule {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#row {{ background: transparent; border-radius: 5px; }}
QFrame#row:hover {{ background: rgba(53,80,93,0.45); }}
QFrame#row[open="true"] {{ background: {RAISED}; }}
QFrame#note {{ background: transparent; border: none; border-left: 3px solid {GOOD}; }}
QFrame#panel {{ background: {RAISED}; border: none; border-radius: 6px; }}
QFrame#goal {{ background: {RAISED}; border: none; border-radius: 5px; }}
QFrame#goal:hover {{ background: {LINE}; }}

QProgressBar {{ background: {LINE}; border: none; border-radius: 1px; max-height: 3px; min-height: 3px; }}
QProgressBar::chunk {{ background: {SCIENCE}; border-radius: 1px; }}
QProgressBar#culture::chunk {{ background: {CULTURE}; }}
QProgressBar#best::chunk {{ background: {BRASS}; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QTextBrowser {{ background: {RAISED}; border: none; border-radius: 6px; padding: 6px; }}
QLineEdit, QComboBox {{ background: {GROUND}; border: 1px solid {LINE}; border-radius: 4px; padding: 5px 8px; color: {TEXT}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {BRASS}; }}
QComboBox QAbstractItemView {{ background: {RAISED}; color: {TEXT}; selection-background-color: {LINE}; }}
QScrollBar:vertical {{ width: 7px; background: transparent; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QSlider::groove:horizontal {{ height: 3px; background: {LINE}; border-radius: 1px; }}
QSlider::handle:horizontal {{ width: 11px; margin: -4px 0; border-radius: 5px; background: {DIM}; }}
QSlider::handle:horizontal:hover {{ background: {BRASS}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QMenu {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 26px 6px 24px; border-radius: 3px; }}
QMenu::item:selected {{ background: {LINE}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
"""
