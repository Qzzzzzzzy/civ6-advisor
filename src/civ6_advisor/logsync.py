"""把每次运行的记录（runlog.py）自动存到玩家自己的 GitHub 私有仓库。

- 默认关。要玩家自己建仓库、生成令牌，令牌只存在这台电脑上，只能写那一个仓库。
- 仓库是公开的就不传：记录里有对局内容和系统信息，不该让所有人看到。
- 在自己的线程里慢慢传。传不上去就留在本机，过一会儿、或者下次打开时再传，绝不影响游戏和界面。

别人的记录不会传给作者：那需要把一个能写作者仓库的令牌放进公开的安装包，谁都能拆出来用。
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import ssl
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from civ6_advisor import runlog, steplog

API = "https://api.github.com"
REPO = "civ6-advisor-logs"
NEW_REPO = "https://github.com/new?" + urlencode(
    {"name": REPO, "visibility": "private", "description": "文明6军师的运行记录（自动上传，只有我能看）"}, quote_via=quote)
NEW_TOKEN = "https://github.com/settings/personal-access-tokens/new?" + urlencode(
    {"name": REPO, "description": "让文明6军师把运行记录存进 civ6-advisor-logs", "expires_in": 366, "contents": "write"}, quote_via=quote)
TOKEN = re.compile(r"github_pat_\w{20,}|ghp_\w{20,}")

RETRY = (60, 300, 900, 1800)  # 传不上去时隔多少秒再试
EVERY_SAVES = 10  # 平时每存几次（一回合一次）传一次
EVERY_SECONDS = 900

WHEN = "读到第一回合、每 10 回合、和游戏断开、退出时各存一次"

README = """# 文明6军师的运行记录

[文明6军师](https://github.com/Qzzzzzzzy/civ6-advisor) 自动存进来的，每次运行一个文件，按日期分文件夹。

里面有：系统和版本、每项读取的耗时、每回合给过的建议、读到的游戏数据、报错和崩溃信息。
不含 API Key、令牌和电脑用户名。

不想再存：在启动器的「运行日志」里点「断开」。旧的文件可以随便删。
"""


class Refused(Exception):
    """重试也没用：令牌不对、仓库不对。要玩家自己处理。"""


class Later(Exception):
    """网络不通、GitHub 忙：过会儿再试。"""


# ------------------------------------------------------------------ GitHub


def _tls() -> ssl.SSLContext:
    """系统里的证书和自带的都认：国内常用的 GitHub 加速工具会往系统里装自己的证书。"""
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


class GitHub:
    def __init__(self, token: str):
        self.repo = ""  # 连上以后是「用户名/civ6-advisor-logs」
        self._http = httpx.Client(base_url=API, verify=_tls(), follow_redirects=True,
                                  timeout=httpx.Timeout(60, connect=15),
                                  headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                           "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "civ6-advisor"})

    def close(self) -> None:
        self._http.close()

    def _call(self, method: str, url: str, **kw) -> httpx.Response:
        try:
            r = self._http.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise Later(f"连不上 GitHub（{type(e).__name__}）") from e
        if r.status_code == 401:
            raise Refused("令牌不对，或者已经过期了。重新生成一个再连")
        if r.status_code >= 500 or r.status_code == 429 or (r.status_code == 403 and "rate limit" in r.text.lower()):
            raise Later(f"GitHub 暂时不可用（{r.status_code}）")
        return r

    def connect(self) -> str:
        """确认令牌能用、仓库是私有的、写得进去。返回仓库全名。"""
        who = self._call("GET", "/user").json().get("login")
        if not who:
            raise Refused("令牌读不到你的 GitHub 账号，重新生成一个再连")
        repo = f"{who}/{REPO}"
        r = self._call("GET", f"/repos/{repo}")
        if r.status_code != 200:
            raise Refused(f"找不到 {repo}。先建好这个仓库；已经建好的话，是生成令牌时没有选中它")
        if not r.json().get("private"):
            raise Refused(f"{repo} 是公开的，所有人都能看到你的记录，所以没有传。把它改成私有再连")
        self.repo = repo
        self.put("README.md", README, "说明", only_new=True)
        return repo

    def put(self, path: str, text: str, message: str, sha: str = "", only_new: bool = False) -> str:
        """写一个文件，返回它的 sha。已经有这个文件时要带上旧的 sha；不知道就先问。"""
        url = f"/repos/{self.repo}/contents/{quote(path)}"
        body = {"message": message, "content": base64.b64encode(text.encode()).decode()}
        for _ in range(3):
            r = self._call("PUT", url, json=body | ({"sha": sha} if sha else {}))
            if r.status_code in (200, 201):
                return r.json()["content"]["sha"]
            if r.status_code not in (409, 422):  # 403、404：没有写的权限
                raise Refused(f"写不进 {self.repo}。生成令牌时，Contents 要选 Read and write，仓库要选中 {REPO}")
            if only_new and r.status_code == 422:
                return ""
            old = self._call("GET", url)
            sha = old.json().get("sha", "") if old.status_code == 200 else ""
            if r.status_code == 409 and "is empty" in old.text:
                raise Refused(f"{self.repo} 还是空的，写不进去。在仓库网页上随便建一个文件再连")
        raise Later("GitHub 上的文件一直对不上")


# ------------------------------------------------------------------ 后台上传


class LogSync:
    """一个后台线程，把 runs/ 里变过的记录传上去。"""

    def __init__(self, token: str, folder: Path | None = None):
        self.folder = folder or steplog.DIR / "runs"
        self.repo = ""
        self.status = "正在连接 GitHub…"
        self.ok = True  # False：要玩家处理（令牌、仓库不对）
        self._token, self._gh = token, None  # 连接在后台线程里建：读证书要时间，代理设置古怪时还可能报错
        self._wake, self._quit = threading.Event(), threading.Event()
        self._saves, self._pushed_at = EVERY_SAVES, 0.0  # 第一次存就传，早点知道通不通
        self._done = self._load()
        self._thread = threading.Thread(target=self._main, name="civ6-logs", daemon=True)

    def start(self) -> "LogSync":
        self._wake.set()  # 先把上次没传完的传了
        self._thread.start()
        return self

    def push(self, now: bool = False) -> None:
        """记录更新了。平时攒几回合传一次，now=True（断开、退出、玩家点了按钮）马上传。"""
        self._saves += 1
        if now or self._saves >= EVERY_SAVES or time.monotonic() - self._pushed_at > EVERY_SECONDS:
            self._saves, self._pushed_at = 0, time.monotonic()
            self._wake.set()

    def finish(self, wait: float) -> None:
        """退出前把最后一份传掉，最多等这么久；没传完的下次打开时再传。"""
        self._quit.set()
        self._wake.set()
        self._thread.join(wait)

    # ---------------- 线程里

    def _main(self) -> None:
        fails = 0
        while True:
            self._wake.wait(RETRY[min(fails, len(RETRY)) - 1] if fails else None)
            self._wake.clear()
            leaving = self._quit.is_set()  # 先记下来：传的时候才说要退出的，再转一圈把最后一份也传了
            try:
                self._sync()
                fails = 0
            except Later as e:
                fails += 1
                self.status = f"{e}，记录留在这台电脑上，晚点再传"
            except Refused as e:
                self.ok, self.status = False, str(e)
                steplog.note(f"运行记录没有上传：{e}")
                break
            except Exception as e:  # noqa: BLE001
                fails += 1
                self.status = f"上传出错：{str(e)[:80]}"
                steplog.note(f"上传运行记录出错 {type(e).__name__}: {str(e)[:200]}")
            if leaving:
                break
        if self._gh is not None:
            self._gh.close()

    def _sync(self) -> None:
        if self._gh is None:
            self._gh = GitHub(self._token)
        if not self.repo:
            self.repo = self._gh.connect()
            self.status = f"已连上 {self.repo}"
        for path in runlog.all_runs(self.folder):
            try:
                text = runlog.read(path)
            except OSError:
                continue
            name, md5 = f"{path.parent.name}/{path.name}", hashlib.md5(text.encode()).hexdigest()
            old = self._done.get(name, {})
            if old.get("md5") == md5:
                continue
            self.status = "正在上传…"
            sha = self._gh.put(name, text, summary(text), old.get("sha", ""))
            self._done[name] = {"md5": md5, "sha": sha}
            self._save()
            self.status = f"{time.strftime('%H:%M')} 已存到 GitHub"

    # ---------------- 传过哪些

    def _load(self) -> dict:
        try:
            data = json.loads((self.folder / "uploaded.json").read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        keep = {f"{p.parent.name}/{p.name}" for p in runlog.all_runs(self.folder)}
        self._done = {k: v for k, v in self._done.items() if k in keep}
        try:
            (self.folder / "uploaded.json").write_text(json.dumps(self._done), encoding="utf-8")
        except OSError:
            pass


def summary(text: str) -> str:
    """记录第二行的「概要」，拿来当这次提交的说明。"""
    m = re.search(r"^概要：(.+)$", text[:400], re.M)
    return m[1] if m else "运行记录"


# ------------------------------------------------------------------ 全程序共用一个：悬浮窗关了再开，不用重连


current: LogSync | None = None


def start(token: str) -> LogSync | None:
    """用这个令牌开始自动上传；空的就停掉。"""
    global current
    if current is not None:
        current.finish(0)
        current = None
    if token:
        current = LogSync(token).start()
    return current


def push(now: bool = False) -> None:
    if current is not None:
        current.push(now)


def finish(wait: float = 6.0) -> None:
    if current is not None:
        current.finish(wait)


def describe() -> str:
    """现在的状态，给界面显示。没开就是空的。"""
    if current is None:
        return ""
    return current.status + (f"。{WHEN}" if current.ok and current.repo else "")
