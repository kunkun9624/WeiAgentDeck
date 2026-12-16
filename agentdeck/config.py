"""Local-only configuration. No HTTP endpoint accepts executable paths."""
from __future__ import annotations

import ipaddress
import json
import socket
from pathlib import Path

_NETWORKS = tuple(
    ipaddress.IPv4Network(net) for net in
    ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def allowed_address(address: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(address)
    except (ValueError, TypeError):
        return False
    return any(ip in network for network in _NETWORKS)


def resolve_host(host: str = "auto") -> str:
    """Select one bindable LAN address, otherwise fail closed to loopback."""
    if host != "auto":
        if not allowed_address(host):
            raise ValueError("仅允许绑定私有 IPv4 地址或回环地址，如 127.0.0.1。")
        return host

    candidates = []
    try:
        # UDP connect only asks the kernel which local address it would route
        # from. It sends no payload. TEST-NET-1 is reserved for documentation.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            candidates.append(sock.getsockname()[0])
    except OSError:
        pass
    try:
        candidates.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    for ip in dict.fromkeys(candidates):
        if allowed_address(ip) and not ip.startswith("127."):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.bind((ip, 0))
                return ip
            except OSError:
                continue
    return "127.0.0.1"


def validate_commands(commands: object) -> dict[str, list[str]]:
    if not isinstance(commands, dict) or commands.keys() - {"codex", "claude", "gemini"}:
        raise ValueError("命令配置仅支持 codex、claude 和 gemini。")
    for key, argv in commands.items():
        if (not isinstance(argv, list) or not 1 <= len(argv) <= 64
                or any(not isinstance(arg, str) or len(arg) > 4096
                       or any(ord(c) < 32 for c in arg) for arg in argv)
                or not argv[0].strip()):
            raise ValueError(f"{key} 命令应为非空字符串数组，首项为可执行文件。")
        for arg in argv:
            arg.encode("utf-8")  # Reject unpaired surrogate escapes from JSON.
    return {key: list(argv) for key, argv in commands.items()}


def load_commands(path: Path | None) -> dict[str, list[str]]:
    if path is None:
        return {}
    try:
        config = json.loads(path.expanduser().read_text(encoding="utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("无法解析配置，请使用 UTF-8 编码的 JSON。") from exc
    if not isinstance(config, dict) or set(config) != {"commands"}:
        raise ValueError("配置文件的顶层必须且仅能包含 commands。")
    return validate_commands(config["commands"])
