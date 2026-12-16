"""Private origin checks and pairing instructions. Never start a tunnel here."""
from __future__ import annotations

import os
import re
import shutil
from urllib.parse import urlsplit

from . import qr


_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_FORWARDED = ("Forwarded", "X-Forwarded-Host", "X-Forwarded-For", "X-Forwarded-Proto",
              "X-Real-IP", "CF-Connecting-IP", "Tailscale-User-Login")


def validate_public_url(value, host, tls_context):
    """Only a local operator can opt into trusting a same-host HTTPS proxy."""
    if value is None:
        return None
    if host != "127.0.0.1" or tls_context is not None:
        raise ValueError("--public-url 需要绑定 127.0.0.1，由同一台电脑上的代理提供 HTTPS。")
    error = "请提供完整的 HTTPS 域名，如 https://deck.example.org，不含账号、路径或参数。"
    if not isinstance(value, str) or not re.fullmatch(
            r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/?", value):
        raise ValueError(error)
    parsed = urlsplit(value)
    name = parsed.hostname or ""
    labels = name.split(".")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError(error) from None
    if (len(name) > 253 or len(labels) < 2 or labels[-1] == "localhost"
            or not re.search("[a-z]", labels[-1]) or port == 0
            or not all(_DNS_LABEL.fullmatch(part) for part in labels)):
        raise ValueError(error)
    return "https://" + name + (f":{port}" if port and port != 443 else "")


def request_context(server, headers, peer):
    """Return (remote, https) after validating the browser authority and origin.

    Forwarded headers never grant access. TLS termination is trusted only on a
    configured loopback proxy with the exact public host. Proxies must enforce
    HTTPS externally. Even a rewritten host can't bypass remote confirmation.
    """
    host, port = server.server_address
    public = server.public_url
    if len(headers.get_all("Host", [])) != 1:
        raise ValueError("请使用终端显示的连接地址")
    authority = headers["Host"].lower()
    if public and peer.startswith("127.") and f"https://{authority}" == public:
        proto = headers.get_all("X-Forwarded-Proto", [])
        if proto and proto != ["https"]:
            raise ValueError("远程入口仅允许 HTTPS，请检查代理配置")
        origin = public
        secure = True
    else:
        names = {host}
        if host.startswith("127."):
            names.add("localhost")
        allowed = {f"{name}:{port}" for name in names}
        if port == (443 if server.tls_context else 80):
            allowed.update(names)
        if authority not in allowed or any(field in headers for field in _FORWARDED):
            raise ValueError("请使用终端显示的连接地址，反向代理需保留原始 Host")
        origin = f"{server.scheme}://{authority}"
        secure = server.scheme == "https"
    origins = headers.get_all("Origin", [])
    if origins and origins != [origin]:
        raise ValueError("仅允许同源请求")
    return bool(public) or not peer.startswith("127."), secure


def origin_for(server):
    host, port = server.server_address
    return getattr(server, "public_url", None) or f"{server.scheme}://{host}:{port}"


def pairing_link(server):
    return f"{origin_for(server)}/#token={server.token}"


def inspect_remote(server=None):
    """Inspect PATH only. An HTTP request must never execute a local binary."""
    host, port = server.server_address if server else ("127.0.0.1", 8765)
    public = server.public_url if server else None
    mode = "proxy" if public else "local" if host.startswith("127.") else "lan"
    origin = origin_for(server) if server else f"http://{host}:{port}"
    command = "py -3" if os.name == "nt" else "python3"
    result = {
        "mode": mode,
        "public_url": public,
        "origin": origin,
        "https": origin.startswith("https://"),
        "port": port,
        "windows": os.name == "nt",
        "qr": "",
        "guidance": {
            "lan": f"{command} -m agentdeck --host auto --port {port}",
            "tailscale": f"tailscale serve {port}",
            "cloudflared": (f"创建命名隧道，回源 http://127.0.0.1:{port}，保留 Host，"
                            "仅开放 HTTPS 并设置 Access。临时隧道不支持 SSE。"),
            "frpc": (f"配置 HTTPS 代理与访问控制，保留 Host，"
                     f"回源 http://127.0.0.1:{port}。"),
        },
    }
    if server and mode != "local":
        try:
            result["qr"] = qr.svg_uri(pairing_link(server))
        except ValueError:
            # Long custom tokens remain usable via the terminal link.
            pass
    for name in ("cloudflared", "frpc", "tailscale"):
        installed = bool(shutil.which(name))
        result[name] = {"installed": installed, "status": "available" if installed else "not_installed"}
    return result
