"""文明6 本地配置：找 AppOptions.txt、切换无边框全屏、打开 Tuner、找到并启动游戏。

在哪个平台买的都一样用。各平台的版本只有两处不同：设置文件夹的名字（Epic 版后面多一个「(Epic)」）和启动方式。

AppOptions.txt 是 "键 值" 一行一项的文本文件。修改前会备份成 AppOptions.txt.civ6advisor.bak，
可以随时恢复。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

IS_WIN = sys.platform == "win32"
BACKUP_SUFFIX = ".civ6advisor.bak"
EPIC_APP = "Kinglet"  # 文明6 本体在 Epic 里的代号；各个 DLC 是 KingletAztec 这样的

_FOLDER = re.compile(r"Sid Meier's Civilization VI( \(.+\))?", re.I)  # 「…VI」「…VI (Epic)」，不要「…VII」
_LINE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s+)(\S+)(.*)$")


# ------------------------------------------------------------------ 找文件


def settings_roots() -> list[Path]:
    """各版本的设置文件夹放在哪些地方。"""
    home = Path.home()
    if IS_WIN:
        roots = [home / "Documents" / "My Games"]
        if local := os.environ.get("LOCALAPPDATA"):
            roots.append(Path(local) / "Firaxis Games")
        if cloud := os.environ.get("OneDrive"):  # 「文档」被 OneDrive 搬走了
            roots.append(Path(cloud) / "Documents" / "My Games")
        return roots
    if sys.platform == "darwin":
        return [home / "Library/Application Support/Sid Meier's Civilization VI/Firaxis Games"]
    return [home / ".local/share/aspyr-media"]


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def last_played(options: Path) -> float:
    """这个版本最近一次玩是什么时候。游戏每次运行都会写脚本日志，比看设置文件准。"""
    return max(_mtime(options), _mtime(options.parent / "Logs" / "Lua.log"))


def find_all_appoptions() -> list[Path]:
    """每个装过的版本各一份设置，最近玩过的排最前。同一个版本新旧两个位置都有时，取正在用的那份。"""
    best: dict[str, Path] = {}
    for root in settings_roots():
        try:
            folders = [d for d in root.iterdir() if _FOLDER.fullmatch(d.name)]
        except OSError:
            continue
        for d in folders:
            p, key = d / "AppOptions.txt", d.name.lower()
            if p.is_file() and (key not in best or last_played(p) > last_played(best[key])):
                best[key] = p
    return sorted(best.values(), key=last_played, reverse=True)


def find_appoptions() -> Path | None:
    """最近玩的那个版本的设置。"""
    return next(iter(find_all_appoptions()), None)


# ------------------------------------------------------------------ 读 / 改


def read_options(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if line.lstrip().startswith(";"):
            continue
        m = _LINE.match(line)
        if m:
            out[m.group(2)] = m.group(4)
    return out


@dataclass
class PatchResult:
    text: str
    changes: list[str] = field(default_factory=list)  # 人能看懂的改动说明
    borderless_key: str | None = None  # 找到的无边框设置项名
    warnings: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.changes)


def patch_options(text: str, borderless: bool = True, tuner: bool = True) -> PatchResult:
    """返回改好的文本。只改已有的行；EnableTuner 不存在时追加到末尾。"""
    want: dict[str, str] = {}
    if tuner:
        want["EnableTuner"] = "1"
    opts = read_options(text)
    res = PatchResult(text)
    if borderless:
        want["FullScreen"] = "0"
        bkeys = [k for k in opts if "borderless" in k.lower()]
        if bkeys:
            res.borderless_key = bkeys[0]
            for k in bkeys:
                want[k] = "1"
        else:
            res.warnings.append(
                "配置文件里没找到无边框选项，只关闭了独占全屏（游戏会以窗口模式启动）。"
                "进游戏后在 设置→图形 里把窗口模式选成「无边框窗口」即可，之后会自动记住。"
            )

    lines = text.splitlines(keepends=True)
    seen = set()
    for i, line in enumerate(lines):
        if line.lstrip().startswith(";"):
            continue
        m = _LINE.match(line.rstrip("\r\n"))
        if not m or m.group(2) not in want:
            continue
        key, old = m.group(2), m.group(4)
        seen.add(key)
        new = want[key]
        if old != new:
            eol = line[len(line.rstrip("\r\n")):]
            lines[i] = f"{m.group(1)}{key}{m.group(3)}{new}{m.group(5)}{eol}"
            res.changes.append(f"{key}: {old} → {new}")

    for key, val in want.items():
        if key not in seen and key in ("EnableTuner",):
            eol = "\r\n" if "\r\n" in text else "\n"
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += eol
            lines.append(f"{key} {val}{eol}")
            res.changes.append(f"{key}: (新增) {val}")
    res.text = "".join(lines)
    return res


def describe_mode(opts: dict[str, str]) -> str:
    if any("borderless" in k.lower() and v == "1" for k, v in opts.items()):
        return "无边框全屏"
    if opts.get("FullScreen") == "1":
        return "独占全屏"
    if opts.get("FullScreen") == "0":
        return "窗口模式"
    return "未知"


def apply(path: Path, borderless: bool = True, tuner: bool = True) -> PatchResult:
    """备份（只在第一次备份，保留最原始的设置）后写入。"""
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    res = patch_options(text, borderless, tuner)
    if res.changed:
        st = path.stat()
        bak = path.with_name(path.name + BACKUP_SUFFIX)
        if not bak.exists():
            shutil.copy2(path, bak)
        path.write_text(res.text, encoding="utf-8", newline="")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))  # 时间留着原来的：靠它判断最近玩的是哪个版本
    return res


def restore(path: Path) -> bool:
    bak = path.with_name(path.name + BACKUP_SUFFIX)
    if not bak.exists():
        return False
    shutil.copy2(bak, path)
    bak.unlink()
    return True


def has_backup(path: Path) -> bool:
    return path.with_name(path.name + BACKUP_SUFFIX).exists()


# ------------------------------------------------------------------ 启动游戏 / 进程


def _epic_records() -> list[dict]:
    """Epic 装了哪些游戏。新旧两代 Epic 启动器记在不同的地方，字段名也不一样，统一成新的。"""
    out: list[dict] = []
    old = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    for f in old.glob("*.item"):
        try:
            d = json.loads(f.read_text(encoding="utf-8-sig", errors="replace"))
            out.append({"namespace": d.get("CatalogNamespace"), "itemId": d.get("CatalogItemId"), "artifactId": d.get("AppName")})
        except (OSError, ValueError, AttributeError):
            continue
    # 新的是一份流水账：第一行是表头，之后一行一次变动，同一个安装以最后一行为准
    latest: dict[str, dict] = {}
    try:
        log = Path(os.environ["LOCALAPPDATA"]) / "com.epicgames.eglv2" / "installations.jsonl"
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except (KeyError, OSError):
        lines = []
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("installationId"):
            latest[d["installationId"]] = d
    return out + [d for d in latest.values() if not d.get("deleted")]


def _epic_url() -> str | None:
    for d in _epic_records():
        if d.get("artifactId") == EPIC_APP:
            ids = [d["namespace"], d["itemId"], EPIC_APP] if d.get("namespace") and d.get("itemId") else [EPIC_APP]
            return f"com.epicgames.launcher://apps/{'%3A'.join(ids)}?action=launch&silent=true"
    return None


def _steam_url() -> str | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\Apps\289070") as k:
            return "steam://rungameid/289070" if winreg.QueryValueEx(k, "Installed")[0] else None
    except (ImportError, OSError):
        return None


def installed() -> dict[str, str]:
    """电脑上装了哪个平台的文明6 → 启动它用的链接。"""
    return {k: url for k, url in (("Epic", _epic_url()), ("Steam", _steam_url())) if url}


def launch_game() -> bool:
    """打开文明6。两个平台都装了就开最近玩的那个；没找到装在哪返回 False。"""
    games = installed()
    if not games:
        return False
    last = find_appoptions()
    name = "Epic" if last and last.parent.name.lower().endswith("(epic)") else "Steam"
    os.startfile(games.get(name) or next(iter(games.values())))  # type: ignore[attr-defined]
    return True


def game_running() -> bool:
    if not IS_WIN:
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False
    return "civilizationvi" in out  # CivilizationVI.exe / CivilizationVI_DX12.exe
