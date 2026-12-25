"""假的 GitHub：只有上传记录用到的那几个接口，回答的状态码照官方文档来。"""

import base64
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote


class FakeGitHub:
    def __init__(self):
        self.tokens = {"github_pat_good": "write", "github_pat_readonly": "read"}
        self.private = True
        self.exists = True
        self.files: dict[str, str] = {}
        self.commits: list[tuple[str, str]] = []  # (文件, 说明)
        self.requests: list[str] = []
        self.fail = 0  # 接下来几次请求都回 502
        self.limited = 0  # 接下来几次请求都说太频繁
        self.hang = 0.0  # 每次请求先拖这么久
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _go(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.requests.append(f"{self.command} {unquote(self.path)}")
                time.sleep(fake.hang)
                code, out = fake.answer(self.command, unquote(self.path), self.headers.get("Authorization", ""), body)
                data = json.dumps(out).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_PUT = _go

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    @staticmethod
    def sha(text: str) -> str:
        return hashlib.sha1(text.encode()).hexdigest()

    def answer(self, method, path, auth, body):
        if self.fail:
            self.fail -= 1
            return 502, {"message": "Bad gateway"}
        if self.limited:
            self.limited -= 1
            return 403, {"message": "You have exceeded a secondary rate limit."}
        can = self.tokens.get(auth.removeprefix("Bearer "))
        if can is None:
            return 401, {"message": "Bad credentials"}
        if path == "/user":
            return 200, {"login": "me"}
        base = "/repos/me/civ6-advisor-logs"
        if not path.startswith(base) or not self.exists:
            return 404, {"message": "Not Found"}
        if path == base:
            return 200, {"full_name": "me/civ6-advisor-logs", "private": self.private}
        name = path.removeprefix(base + "/contents/")
        if method == "GET":
            return (200, {"sha": self.sha(self.files[name])}) if name in self.files else (404, {"message": "Not Found"})
        if can != "write":
            return 403, {"message": "Resource not accessible by personal access token"}
        d = json.loads(body)
        if name in self.files and "sha" not in d:
            return 422, {"message": "Invalid request.\n\n\"sha\" wasn't supplied."}
        if name in self.files and d["sha"] != self.sha(self.files[name]):
            return 409, {"message": f"{name} does not match {d['sha']}"}
        new = name not in self.files
        self.files[name] = base64.b64decode(d["content"]).decode()
        self.commits.append((name, d["message"]))
        return 201 if new else 200, {"content": {"sha": self.sha(self.files[name])}}
