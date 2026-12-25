"""从玩家自己的游戏里读名字：单位、建筑、区域、科技、政策……

军师自带的译名是手写的，和玩家屏幕上看到的不一定一样；新手照着建议去生产列表里找，差一个字就找不到。
所以第一次连上时把名字整份读下来存好，之后直接用。游戏版本、语言、模组没变就不再读。
只读这几张表的「类型名 → 显示名」，不读说明文字，分几次读完，每次一两百行。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from civ_mcp.lua._helpers import SENTINEL

from civ6_advisor import names

# 每一组一次读完。表名 → 主键
GROUPS = (
    {"Units": "UnitType"},
    {"Buildings": "BuildingType", "Districts": "DistrictType", "Improvements": "ImprovementType"},
    {"Resources": "ResourceType", "Projects": "ProjectType", "Technologies": "TechnologyType", "Civics": "CivicType"},
    {"Policies": "PolicyType", "Governments": "GovernmentType", "Beliefs": "BeliefType", "Governors": "GovernorType",
     "GovernorPromotions": "GovernorPromotionType"},
)
PER_LINE = 12

# 游戏版本 + 语言 + 几张主要的表有多少行：装卸模组、换语言、游戏更新都会变
SIG_LUA = (
    "local t = {} "
    "pcall(function() t[#t + 1] = UI.GetAppVersion() end) "
    "pcall(function() t[#t + 1] = Locale.GetCurrentLanguage().Type end) "
    'for _, k in ipairs({"Units", "Buildings", "Districts", "Resources", "Policies"}) do '
    "local n = 0 pcall(function() for _ in GameInfo[k]() do n = n + 1 end end) t[#t + 1] = n end "
    f'print("SIG|" .. table.concat(t, "|")) print("{SENTINEL}")'
)


def group_lua(tables: dict[str, str]) -> str:
    want = ", ".join(f'{{"{t}", "{k}"}}' for t, k in tables.items())
    return (
        "local out = {} "
        "local function flush() if #out > 0 then print('NM|' .. table.concat(out, '|')) out = {} end end "
        f"for _, w in ipairs({{{want}}}) do pcall(function() "
        "for r in GameInfo[w[1]]() do "
        "local k = r[w[2]] "
        "if k and r.Name then "
        "local ok, s = pcall(Locale.Lookup, r.Name) "
        "if ok and s then out[#out + 1] = k .. '=' .. s:gsub('[|\\r\\n]', ' ') end "
        f"if #out >= {PER_LINE} then flush() end end end end) end flush() "
        f'print("{SENTINEL}")'
    )


def parse_sig(lines: list[str]) -> str:
    return next((ln[4:] for ln in lines if ln.startswith("SIG|")), "")


def parse_names(lines: list[str]) -> dict[str, str]:
    out = {}
    for ln in lines:
        if ln.startswith("NM|"):
            for pair in ln[3:].split("|"):
                k, _, v = pair.partition("=")
                v = v.strip()
                if k and v and v != k and not v.startswith("LOC_"):  # 没翻译的原样返回键名，不要
                    out[k] = v
    return out


def cache_file() -> Path:
    return Path(os.environ.get("CIV6_ADVISOR_HOME", Path.home() / ".civ6-advisor")) / "game_names.json"


def load() -> str:
    """启动时先用上次存的名字。返回它的版本签名，没有就是空。"""
    try:
        data = json.loads(cache_file().read_text(encoding="utf-8"))
        names.use_game_names(data["names"])
        return str(data["sig"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def save(sig: str, table: dict[str, str]) -> None:
    path = cache_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sig": sig, "names": table}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
