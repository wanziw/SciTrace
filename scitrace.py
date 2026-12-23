#!/usr/bin/env python3
"""SciTrace personal notebook. No third-party runtime dependencies."""
import argparse
import difflib
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import threading
import webbrowser

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import scitrace_store as notebook
import scitrace_quality as quality
import scitrace_rubric as rubric
import scitrace_model as model
from scitrace_traces import Inbox

FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/model.js": ("model.js", "text/javascript"),
    "/rubric.js": ("rubric.js", "text/javascript"),
    "/production.js": ("production.js", "text/javascript"),
    "/inbox.js": ("inbox.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
MAX_BODY = 650000


def changes(raw):
    left, right = (notebook.text(raw.get(k), 32000) for k in ("before", "after"))
    a, b = left.splitlines(), right.splitlines()
    if len(a) + len(b) > 3000:
        return {"error": "片段超过 3000 行，请缩短后再比对。"}
    diff = list(difflib.unified_diff(a, b, n=3, lineterm=""))[2:]
    return {
        "data": {
            "lines": diff,
            "added": sum(s.startswith("+") for s in diff),
            "removed": sum(s.startswith("-") for s in diff),
        }
    }


class Backend:
    def __init__(self, host, traces=False, demo=False):
        if demo and (host is not None or traces):
            raise ValueError("Demo cannot access SSH or local transcripts")
        self.demo = demo
        self.assistant = None if demo else model.Assistant()
        self.host = host
        if demo:
            from scitrace_demo import DemoInbox

            self.inbox = DemoInbox()
        else:
            self.inbox = Inbox() if traces else None
        self.lock = threading.Lock()
        self.memory = None
        if host:
            source = "\n".join(
                (ROOT / name).read_text(encoding="utf-8")
                for name in ("scitrace_quality.py", "scitrace_store.py")
            )
            self.command = [
                "ssh",
                "-T",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=7",
                "-o",
                "ConnectionAttempts=1",
                "-o",
                "ClearAllForwardings=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                host,
                "python3 -I -B -u -c " + shlex.quote(source) + " --ssh-worker",
            ]
        else:
            self.memory = notebook.open_db()

    def call(self, req):
        op = req.get("op")
        if op == "setup":
            return {
                "data": dict(
                    traces=bool(self.inbox) and not self.demo,
                    demo=self.demo,
                    categories=notebook.CATEGORIES,
                    sample_options=quality.SAMPLE_OPTIONS,
                    model=self.assistant.status() if self.assistant else None,
                    providers=(
                        {}
                        if self.demo
                        else {
                            key: dict(title=value[0], default=value[3])
                            for key, value in model.PROVIDERS.items()
                        }
                    ),
                    storage="ssh" if self.host else "memory",
                )
            }
        if isinstance(op, str) and op.startswith("model_"):
            if not self.assistant:
                return {"error": "合成演示不连接模型服务"}
            try:
                return {"data": self.assistant.call(req)}
            except ValueError as exc:
                return {"error": str(exc)}
        if op == "diff":
            return changes(req)
        if op == "sample_check":
            try:
                data = quality.sample_data(req.get("sample"))
                return {"data": quality.sample_quality(data, notebook.same_python)}
            except ValueError as exc:
                return {"error": str(exc)}
        if op == "rubric_generate":
            try:
                return {"data": rubric.generate(req)}
            except ValueError as exc:
                return {"error": str(exc)}
        if op in quality.RUBRIC_OPS:
            try:
                req = quality.rubric_request(req)
            except ValueError as exc:
                return {"error": str(exc)}
        elif op in quality.SAMPLE_OPS:
            try:
                req = quality.sample_request(req)
            except ValueError as exc:
                return {"error": str(exc)}
        elif op in ("scan", "dismiss", "accept"):
            if self.inbox is None:
                return {"error": "本次启动未开启本机 Trace。"}
            if op == "scan":
                return {"data": self.inbox.scan()}
            if op == "dismiss":
                return self.inbox.dismiss(req.get("id"), req.get("hide"))
            # Approval is validated here, *before* starting an SSH process.
            key = req.get("request_id")
            if not self.inbox.available(key):
                return {"error": "请重新扫描并选择一条待审核候选。"}
            try:
                note = notebook.approved_note(req)
            except notebook.Invalid as exc:
                return {"error": str(exc)}
            req = dict(op="accept", request_id=key, approved=True, note=note)
        elif op not in (
            "list",
            "get",
            "create",
            "update",
            "confirm",
            "history",
            "reopen",
            "star",
            "trash",
            "restore",
            "purge",
        ):
            return {"error": "不支持的操作。"}
        if self.host:
            response = subprocess.run(
                self.command,
                input=notebook.pack(req).encode() + b"\n",
                capture_output=True,
                timeout=16,
                check=True,
            )
            return json.loads(response.stdout)
        with self.lock:
            return notebook.perform(self.memory, req)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, mime="application/json", cookie=None):
        if not isinstance(body, bytes):
            body = notebook.pack(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'self'; "
            "img-src 'self' data:; script-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        if cookie:
            self.send_header("Set-Cookie", cookie)
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # A closed browser tab cannot receive a second error response.
            return

    def right_host(self):
        return self.headers.get("Host") == self.server.address

    def do_GET(self):
        if not self.right_host() or self.path not in FILES:
            return self.reply(404, {})
        name, mime = FILES[self.path]
        self.reply(200, (ROOT / "web" / name).read_bytes(), mime)

    def do_POST(self):
        server = self.server
        if (
            not self.right_host()
            or self.path != "/api"
            or self.headers.get("Origin") != "http://" + server.address
            or self.headers.get_content_type() != "application/json"
        ):
            return self.reply(403, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                return self.reply(413, {"error": "请缩短输入内容。"})
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict):
                return self.reply(400, {})
            if req.get("op") == "login":
                token = req.get("token", "")
                if isinstance(token, str) and secrets.compare_digest(
                    token.encode(), server.token.encode()
                ):
                    return self.reply(
                        200,
                        {"data": True},
                        cookie=server.cookie
                        + "="
                        + server.session
                        + "; HttpOnly; SameSite=Strict; Path=/api",
                    )
                return self.reply(401, {})
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            if server.cookie not in cookies or not secrets.compare_digest(
                cookies[server.cookie].value.encode(), server.session.encode()
            ):
                return self.reply(401, {})
            result = server.backend.call(req)
            if req.get("op") == "list" and "data" in result:
                result["data"]["storage"] = "ssh" if server.backend.host else "memory"
            return self.reply(200 if "data" in result else 422, result)
        except (subprocess.SubprocessError, OSError):
            return self.reply(
                503, {"error": "远端暂时不可用。请检查 SSH，重试前先刷新列表核对写入结果。"}
            )
        except (ValueError, RecursionError, CookieError, UnicodeError):
            return self.reply(400, {"error": "请求或响应格式有误，请检查输入和连接。"})


def make_server(port, host, traces=False, demo=False):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.address = "127.0.0.1:" + str(server.server_port)
    server.cookie = "scitrace_" + str(server.server_port)
    server.session = secrets.token_urlsafe(32)
    server.token = secrets.token_urlsafe(32)
    server.backend = Backend(host, traces, demo)
    return server


def main():
    parser = argparse.ArgumentParser(description="SciTrace · 科研 AI 错题本")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--ssh", metavar="HOST", help="SSH alias. Remote storage in ~/SciTrace/private"
    )
    mode.add_argument(
        "--memory", action="store_true", help="Temporary notebook. Clears on process exit."
    )
    mode.add_argument(
        "--demo",
        action="store_true",
        help="Synthetic review inbox in memory. No SSH or trace files.",
    )
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument(
        "--traces",
        action="store_true",
        help="Read local Codex and Antigravity transcripts for review in memory",
    )
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.demo and args.traces:
        parser.error("--demo cannot be combined with --traces")
    if args.ssh is not None and not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_@.-]*", args.ssh):
        parser.error("Invalid SSH alias")
    if not 0 <= args.port <= 65535:
        parser.error("Invalid port")
    with make_server(args.port, args.ssh, args.traces, args.demo) as server:
        url = "http://" + server.address + "/#" + server.token
        print("SciTrace v0.4.1 · " + ("远端私人错题本" if args.ssh else "临时内存模式，关闭即清空"))
        if args.demo:
            print("合成演示 · 不读取本机对话，不连接远端。")
        if args.traces:
            print("本机只读扫描 Codex 与 Antigravity。候选经你审核后才会保存。")
        print("保留此窗口。按 Control+C 退出。以下仅供本人在本机打开，请勿分享。")
        print(url, flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
