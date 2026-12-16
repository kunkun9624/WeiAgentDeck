"""Local, same-origin HTTP API and an authenticated SSE change feed."""
from __future__ import annotations

import json
import re
import secrets
import socket
import ssl
import sys
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, security
from .adapters import build_adapters
from .config import allowed_address, resolve_host
from .scheduler import Scheduler
from .store import Conflict, Store
from .provider_api import ProviderAPI
from .remote import inspect_remote, validate_public_url, request_context

_STATIC = Path(__file__).with_name("static")
_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
    ".png": "image/png", ".webmanifest": "application/manifest+json",
    ".ico": "image/x-icon", ".woff2": "font/woff2",
}
_TASK = re.compile(r"/api/tasks/([\w-]+)(?:/(cancel|retry|conversation))?", re.ASCII)
_APPROVAL = re.compile(r"/api/approvals/([\w-]+)(/confirm)?", re.ASCII)


class HTTPError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class DeckServer(ThreadingHTTPServer):
    # Finish request handlers before tearing down SQLite.
    daemon_threads = False
    allow_reuse_address = sys.platform != "win32"
    request_queue_size = 32

    def __init__(self, address, token, concurrency, approval_timeout, tls_context):
        self.token = token
        self.token_expires_at = time.time() + 12 * 60 * 60
        self.tls_context = tls_context
        self.scheme = "https" if tls_context is not None else "http"
        self.project = security.redact(Path.cwd().name.encode("utf-8", "replace").decode("utf-8"))
        self.concurrency = concurrency
        self.approval_timeout = approval_timeout
        self.stopping = threading.Event()
        self.exit_requested = False
        self._slots = threading.BoundedSemaphore(64)
        self._sockets = set()
        self._lock = threading.Lock()
        self._auth_lock = threading.Lock()
        self._auth_failures = {}
        self.challenges = {}
        self.providers = None
        self.store = None
        self.scheduler = None
        super().__init__(address, Handler)
        security.protect(token)

    def service_actions(self):
        # Handle terminal signals between dispatches. Raising in Thread.start
        # can interrupt registration after the request worker already ran.
        if self.exit_requested:
            raise KeyboardInterrupt

    def verify_request(self, request, client_address):
        return allowed_address(client_address[0]) and not self.stopping.is_set()

    def process_request(self, request, client_address):
        request.settimeout(10)
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self._lock:
            self._sockets.add(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release(request)
            raise

    def _release(self, request):
        with self._lock:
            if request not in self._sockets:
                return
            self._sockets.remove(request)
        self._slots.release()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(request)

    def finish_request(self, request, client_address):
        if self.tls_context is None:
            return super().finish_request(request, client_address)
        # Handshake in the bounded request worker so a slow client cannot
        # stall accept(). Keep the wrapped socket available for shutdown.
        try:
            with self.tls_context.wrap_socket(
                request, server_side=True, do_handshake_on_connect=False
            ) as tls:
                with self._lock:
                    if self.stopping.is_set():
                        return
                    self._sockets.add(tls)
                try:
                    tls.do_handshake()
                    super().finish_request(tls, client_address)
                finally:
                    with self._lock:
                        self._sockets.discard(tls)
        except (ssl.SSLError, ConnectionError, TimeoutError):
            return

    def server_close(self):
        if self.stopping.is_set():
            return
        self.stopping.set()
        with self._lock:
            for client in self._sockets:
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        super().server_close()
        if self.scheduler:
            self.scheduler.stop()
        if self.providers:
            self.providers.close()
        if self.store:
            self.store.close()
        security.unprotect(self.token)


class Handler(BaseHTTPRequestHandler):
    server: DeckServer
    server_version = "AgentDeck"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        # The default access log includes untrusted request targets.
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):
            pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Connection", "close")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; object-src 'none'; "
            "frame-ancestors 'none'; form-action 'self'; img-src 'self' data:",
        )
        super().end_headers()

    def _respond(self, status, content_type, data):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, data, status=200):
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._respond(status, "application/json; charset=utf-8", payload)

    def _verify_origin(self):
        try:
            self.remote, self.secure = request_context(
                self.server, self.headers, self.client_address[0]
            )
        except ValueError as exc:
            raise HTTPError(403, str(exc)) from None

    def _verify_token(self):
        if time.time() >= self.server.token_expires_at:
            raise HTTPError(401,"连接会话已过期，请重启服务并重新配对")
        peer=self.client_address[0]
        now=time.monotonic()
        with self.server._auth_lock:
            failures,until=self.server._auth_failures.get(peer,(0,0.0))
            if until>now:
                raise HTTPError(429,"登录尝试过多，请等待 5 分钟后重试")
            if until and until<=now:
                failures,until=0,0.0
        auth = self.headers.get_all("Authorization", [])
        expected = ("Bearer " + self.server.token).encode("ascii")
        valid=(len(auth)==1 and secrets.compare_digest(auth[0].encode("latin1"),expected))
        with self.server._auth_lock:
            if valid:
                self.server._auth_failures.pop(peer,None)
            else:
                failures+=1
                self.server._auth_failures[peer]=(failures,now+300 if failures>=8 else 0.0)
        if not valid:
            if self.server.store:
                try: self.server.store.audit_event(peer,"auth.failed","api","令牌校验失败")
                except sqlite3.Error: pass
            raise HTTPError(401, "连接令牌无效，请重新扫描终端二维码")

    def _read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise HTTPError(415, "需要 application/json")
        lengths = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,12}", lengths[0])):
            raise HTTPError(400, "无效的请求长度")
        length = int(lengths[0])
        if length > 65536:
            raise HTTPError(413, "请求内容超过 64 KiB")
        try:
            obj = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, RecursionError):
            raise HTTPError(400, "JSON 格式错误") from None
        if not isinstance(obj, dict):
            raise HTTPError(400, "需要 JSON 对象")
        return obj

    def _static(self, path):
        name = "index.html" if path == "/" else path[1:]
        if self.command not in {"GET", "HEAD"} or not re.fullmatch(r"[a-zA-Z0-9_-]+\.[a-z0-9]+", name):
            raise HTTPError(404, "找不到资源")
        asset = _STATIC / name
        if asset.suffix not in _TYPES or not asset.is_file():
            raise HTTPError(404, "找不到资源")
        self._respond(200, _TYPES[asset.suffix], asset.read_bytes())

    def _events(self):
        # A revision, not raw log data, is sent over SSE. A new connection
        # always gets the latest revision, so missed events need no replay.
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        previous = None
        last_sent = 0.0
        store = self.server.store
        while not self.server.stopping.is_set() and time.time() < self.server.token_expires_at:
            current = store.revision
            if current != previous:
                self.wfile.write(f'data: {{"revision":{current}}}\n\n'.encode("ascii"))
                previous = current
            elif time.monotonic() - last_sent >= 12:
                self.wfile.write(b": heartbeat\n\n")
            else:
                store.wait(current, 0.5)
                continue
            self.wfile.flush()
            last_sent = time.monotonic()
            self.server.stopping.wait(0.06)  # Coalesce bursts of subprocess output.

    def _api(self, path, query):
        server, method = self.server, self.command
        store, scheduler = server.store, server.scheduler
        if path in ("/api/providers", "/api/models", "/api/credentials", "/api/chat"):
            return server.providers.handle(
                self, path, secure=not self.remote or self.secure, local=not self.remote
            )
        if method == "GET":
            if path == "/api/events":
                return self._events()
            if path == "/api/state":
                return self._json(dict(
                    store.snapshot(), version=__version__, concurrency=server.concurrency,
                    approval_timeout=server.approval_timeout, server_time=time.time(),
                    project=server.project, remote=self.remote, secure=self.secure,
                ))
            if path == "/api/audit":
                return self._json({"events":store.audit_events()})
            if path == "/api/templates":
                return self._json({"templates": store.templates()})
            if path == "/api/workspaces":
                return self._json(store.workspaces())
            if path == "/api/remote":
                return self._json(inspect_remote(server))
            if path == "/api/tasks":
                params = parse_qs(query, max_num_fields=8)
                q = params.get("q", [""])[0]
                status = params.get("status", [""])[0]
                return self._json({"tasks": store.tasks(q=q, status=status)})

        template = re.fullmatch(r"/api/templates/([a-zA-Z0-9_-]+)", path)
        if method == "DELETE" and template:
            store.delete_template(template[1])
            return self._json({"ok": True})
        if method == "POST":
            data = self._read_json()
            if path == "/api/templates":
                return self._json({"template": store.save_template(data)})
            if path == "/api/workspaces":
                if set(data) == {"name"} and isinstance(data["name"], str):
                    return self._json(store.add_workspace(data["name"]))
                if set(data) == {"id"} and isinstance(data["id"], str):
                    return self._json(store.select_workspace(data["id"]))
                raise HTTPError(400, "请提供工作区名称，或选择已有工作区")
            if path == "/api/tasks":
                prompt = data.get("prompt")
                agent = data.get("assistant_id")
                if (set(data) - {"prompt", "assistant_id", "workspace_id", "chat_id", "profile_id"} or not isinstance(agent, str)
                        or not isinstance(prompt, str) or not 1 <= len(prompt) <= 4000
                        or not security.redact(prompt).strip()):
                    raise HTTPError(400, "请选择助手并输入 1 至 4000 个字符的任务")
                try:
                    prompt.encode("utf-8")
                except UnicodeError:
                    raise HTTPError(400, "任务包含无效字符") from None
                self._check_transport(agent)
                task = scheduler.submit(
                    agent, prompt, chat_id=data.get("chat_id"), workspace_id=data.get("workspace_id"),
                    profile_id=data.get("profile_id")
                )
                return self._json(task, 201)
            match = _APPROVAL.fullmatch(path)
            if match:
                return self._approval(match[1], bool(match[2]), data)

        match = _TASK.fullmatch(path)
        if match:
            task_id, action = match.groups()
            if method == "GET" and action == "conversation":
                return self._json({"tasks": store.conversation(task_id)})
            if method == "GET" and not action:
                return self._json(store.get(task_id))
            if method == "DELETE" and not action:
                store.delete(task_id)
                return self._json({"ok": True})
            if method == "POST" and action == "cancel":
                scheduler.cancel(task_id)
                return self._json({"ok": True})
            if method == "POST" and action == "retry":
                task = store.get(task_id)
                if task["status"] not in ("completed", "failed", "cancelled"):
                    raise HTTPError(409, "请等待任务结束后再重跑")
                self._check_transport(task["assistant_id"])
                return self._json(scheduler.submit(
                    task["assistant_id"], task["prompt"], task_id,
                    chat_id=task["chat_id"], workspace_id=task["workspace_id"]
                ), 201)
        raise HTTPError(404, "找不到接口")

    def _check_transport(self, assistant):
        if self.remote and not self.secure and assistant.startswith("model-"):
            raise HTTPError(403, "远程调用模型需要 HTTPS。请在电脑上操作或配置安全连接。")

    def _approval(self, ident, prepare, data):
        decision = data.get("decision")
        if set(data) - {"decision", "confirm", "challenge"} or decision not in ("approve", "reject"):
            raise HTTPError(400, "请选择批准或拒绝")
        server = self.server
        if prepare:
            item = server.store.approval(ident)
            if item["status"] != "pending" or item["expires_at"] <= time.time():
                raise HTTPError(409, "审批已处理或已失效")
            token = secrets.token_urlsafe(24)
            now = time.monotonic()
            with server._auth_lock:
                server.challenges = {k: v for k, v in server.challenges.items() if v[0] > now}
                if len(server.challenges) >= 256:
                    raise HTTPError(429, "待确认的请求过多，请稍后重试")
                server.challenges[token] = (now + 60, ident, decision, self.client_address[0])
            return self._json({"challenge": token})
        if self.remote:
            key = data.get("challenge")
            with server._auth_lock:
                check = server.challenges.pop(key, None) if isinstance(key, str) else None
            if (data.get("confirm") is not True or not check or check[0] <= time.monotonic()
                    or check[1:] != (ident, decision, self.client_address[0])):
                raise HTTPError(428, "远程审批请重新核对并确认")
        server.store.decide(ident, decision, actor=self.client_address[0])
        return self._json({"ok": True})

    def _dispatch(self):
        self.close_connection = True
        try:
            self._verify_origin()
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                raise HTTPError(400, "无效的请求地址")
            if url.path.startswith("/api/"):
                self._verify_token()
                self._api(url.path, url.query)
            else:
                self._static(url.path)
        except HTTPError as exc:
            self._json({"error": str(exc)}, exc.status)
        except KeyError:
            self._json({"error": "任务或审批不存在"}, 404)
        except Conflict as exc:
            self._json({"error": security.redact(str(exc))}, 409)
        except ValueError as exc:
            self._json({"error": security.redact(str(exc))}, 400)
        except sqlite3.Error:
            self._json({"error": "本机数据库不可用，请检查磁盘和文件权限"}, 503)
        except (TimeoutError, ConnectionError):
            return

    do_GET = do_HEAD = do_POST = do_DELETE = _dispatch


def create_server(
    host="127.0.0.1", port=0, *, db_path=":memory:", token=None, commands=None,
    enable_cli=False, concurrency=2, approval_timeout=120, demo_delay=0.85, task_timeout=900,
    tls_context: ssl.SSLContext | None = None, public_url=None,
) -> DeckServer:
    """Bind before opening the database or claiming persisted queue entries."""
    if token is None:
        token = secrets.token_urlsafe(32)
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
        raise ValueError("无效的连接令牌")
    adapters = build_adapters(
        {} if commands is None else commands, enable_cli, demo_delay, task_timeout
    )
    server = DeckServer((resolve_host(host), port), token, concurrency, approval_timeout, tls_context)
    try:
        server.public_url = validate_public_url(public_url, server.server_address[0], tls_context)
        server.store = Store(db_path)
        server.providers = ProviderAPI()
        adapters.update(server.providers.adapters())
        server.scheduler = Scheduler(server.store, adapters, concurrency, approval_timeout)
        server.scheduler.start()
    except BaseException:
        server.server_close()
        raise
    return server
