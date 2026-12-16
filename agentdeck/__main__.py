"""Run the control deck with python -m agentdeck."""
from __future__ import annotations

import argparse
import errno
import os
import shutil
import signal
import sqlite3
import ssl
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__, qr
from .config import load_commands, resolve_host
from .remote import pairing_link, validate_public_url
from .server import create_server


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="agentdeck", description="AgentDeck 指挥台 · 手机上指挥你电脑里的所有 AI 助手。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"AgentDeck {__version__}")
    parser.add_argument("--host", default="127.0.0.1",
                        help="默认限本机，使用 auto 或私有 IPv4 开放可信局域网")
    parser.add_argument("--public-url", help="同机反向代理的完整 HTTPS 地址，仅接受域名")
    parser.add_argument("--open", action=argparse.BooleanOptionalAction, default=False,
                        help="启动成功后在默认浏览器打开配对链接")
    parser.add_argument("--port", type=int, default=8765, help="HTTP 端口，0 表示自动分配")
    parser.add_argument("--cert", type=Path, help="手机信任且匹配本机 IP 的 PEM 证书链，启用 HTTPS")
    parser.add_argument("--key", type=Path, help="配套 PEM 私钥文件，需与 --cert 一起使用")
    parser.add_argument("--db", type=Path, default=Path("~/.agentdeck/agentdeck.sqlite3"),
                        help="SQLite 数据库路径")
    parser.add_argument("--concurrency", type=int, default=2, help="并行任务上限，1 至 32")
    parser.add_argument("--approval-timeout", type=int, default=120, help="审批超时秒数，过期自动拒绝")
    parser.add_argument("--task-timeout", type=int, default=900, help="真实 CLI 运行上限秒数")
    parser.add_argument("--enable-cli", action="store_true", help="允许审批后启动真实 CLI")
    parser.add_argument("--config", type=Path, help="本机命令配置文件，JSON 格式")
    parser.add_argument("--no-qr", action="store_true", help="仅显示配对链接")
    args = parser.parse_args(argv)
    if bool(args.cert) != bool(args.key):
        parser.error("启用 HTTPS 请同时指定 --cert 和 --key")
    if not 0 <= args.port <= 65535:
        parser.error("端口应在 0 至 65535 之间")
    if not 1 <= args.concurrency <= 32:
        parser.error("并发上限应在 1 至 32 之间")
    if not all(1 <= t <= 604800 for t in (args.approval_timeout, args.task_timeout)):
        parser.error("超时时间应为 1 至 604800 秒")
    try:
        args.public_url = validate_public_url(args.public_url, args.host, args.cert)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def _prepare_db(path: Path) -> str:
    if str(path) == ":memory:":
        return str(path)
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Keep an existing database's permissions and contents intact.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    return str(path)


def _tls_context(args):
    if args.cert is None:
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.cert.expanduser(), args.key.expanduser())
    return context


def _announce(server, args):
    host, _ = server.server_address
    url = pairing_link(server)
    print(f"\nAgentDeck v{__version__}  ·  并发 {args.concurrency}  ·  审批时限 {args.approval_timeout} 秒")
    if args.public_url:
        print("请确认这是你设置的 HTTPS 域名，并已开启访问控制。反向代理需保留 Host。")
        print("本程序不会启动隧道。请保持本机代理运行。")
    elif host.startswith("127."):
        if args.host == "auto":
            print("未发现可用的局域网 IPv4 地址，已回退到本机。请检查网络，或用 --host 指定电脑的私有 IPv4。")
        else:
            print("仅限本机。如需手机扫码，请停止服务后用 --host auto 在可信局域网启动。")
    else:
        print("请用同一可信局域网内的手机扫码。切勿映射到公网。")
        if server.tls_context:
            print("HTTPS 已开启。若出现证书警告，请先核对证书与地址。")
        else:
            print("当前为 HTTP 明文传输，请勿处理敏感数据。模型服务需 --cert 与 --key 启用 HTTPS。")
    if args.enable_cli:
        print("真实 CLI 已启用。批准后将以当前用户权限在所选工作区运行，无法逐条拦截内部操作。")
        print(f"默认工作目录 {Path.cwd()}")
    else:
        print("真实 CLI 未开启。演示助手不会写文件，文件助手经批准后可写入专用工作区。")
    print("配对链接与二维码授予控制权限，12 小时或重启后失效。请勿分享或截图。")
    if not args.no_qr and (args.public_url or not host.startswith("127.")):
        try:
            ansi = sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.name != "nt"
            art = qr.render(url, ansi=ansi, columns=shutil.get_terminal_size().columns)
            art.encode(sys.stdout.encoding or "utf-8")
            print(art)
        except (ValueError, UnicodeError):
            print("当前终端无法完整显示二维码，请使用下方链接。")
    print(url)
    print("按 Ctrl+C 停止。\n", flush=True)


def _open_browser(url):
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print("未能自动打开浏览器，请复制终端中的完整配对链接。", flush=True)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = _parse_args(argv)
    try:
        host = resolve_host(args.host)
        commands = load_commands(args.config)
        tls_context = _tls_context(args)
        with create_server(
            host, args.port, db_path=_prepare_db(args.db), commands=commands,
            enable_cli=args.enable_cli, concurrency=args.concurrency,
            approval_timeout=args.approval_timeout, task_timeout=args.task_timeout,
            tls_context=tls_context, public_url=args.public_url,
        ) as server:
            def request_exit(signum, frame):
                server.exit_requested = True

            previous = {sig: signal.signal(sig, request_exit)
                        for sig in (signal.SIGTERM, signal.SIGINT)}
            try:
                _announce(server, args)
                if args.open:
                    # Some browser launchers wait for the window to close.
                    threading.Thread(target=_open_browser, args=(pairing_link(server),),
                                     daemon=True).start()
                server.serve_forever(poll_interval=0.2)
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
    except KeyboardInterrupt:
        print("\n指挥台已停止。")
    except (OSError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, OSError) and (exc.errno == errno.EADDRINUSE
                                       or getattr(exc, "winerror", None) == 10048):
            print(f"端口 {args.port} 已被占用。请先关闭旧窗口的服务，或加 --port 0 自动选择空闲端口。",
                  file=sys.stderr)
        else:
            print(f"无法启动，请检查网络、配置、证书或数据文件。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
