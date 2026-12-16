"""Authenticated diagnostics and same-host HTTPS proxy boundaries."""

import base64
import json
from email.message import Message
from types import SimpleNamespace

import pytest

from agentdeck import qr
from agentdeck.remote import inspect_remote, request_context, validate_public_url


def test_remote_diagnostics_shape():
    result = inspect_remote()
    assert {"cloudflared", "frpc", "tailscale", "guidance"} <= set(result)
    assert "cloudflared" in result["guidance"]
    assert result["mode"] == "local" and not result["qr"]


@pytest.mark.parametrize("url", [
    "http://deck.example.org", "https://", "https://10.1.2.3", "https://a.localhost",
    "https://user@test.example.org", "https://deck.example.org/path",
    "https://deck.example.org?q", "https://deck.example.org#token=abc",
    "https://deck.example.org:65536", "https://deck.example.org:0",
    "https://bad..example.org", "https://bad-.-domain.org", "https://deck.example.org\n",
    "https://localhost", "https://*.ts.net", "https://deck.example.org:443//",
])
def test_public_origin_is_exact_https_dns_only(url):
    with pytest.raises(ValueError):
        validate_public_url(url, "127.0.0.1", None)


def test_proxy_cannot_bind_to_lan_or_terminate_tls_twice():
    url = "https://Deck.Example.org:443/"
    assert validate_public_url(url, "127.0.0.1", None) == "https://deck.example.org"
    for host, tls in (("192.168.1.100", None), ("127.0.0.1", object())):
        with pytest.raises(ValueError):
            validate_public_url(url, host, tls)


def test_lan_qr_uses_listener_and_private_fragment():
    server = SimpleNamespace(server_address=("192.168.1.14", 9981), token="a" * 43,
                             scheme="https", public_url=None, tls_context=object())
    result = inspect_remote(server)
    assert result["mode"] == "lan" and result["https"]
    assert result["origin"] == "https://192.168.1.14:9981"
    assert result["qr"] == qr.svg_uri(result["origin"] + "/#token=" + server.token)
    assert server.token not in json.dumps(result)
    headers = Message()
    headers["Host"] = "192.168.1.14:9981"
    assert request_context(server, headers, "192.168.1.40") == (True, True)
    headers["Host"] = "192.168.1.14:9981"
    with pytest.raises(ValueError):
        request_context(server, headers, "192.168.1.40")


def test_public_host_and_qr_over_loopback(serve):
    host = "agentdeck.my-tailnet-name-example.ts.net:8443"
    url = f"https://{host}"
    headers = {"Host": host, "Origin": url, "X-Forwarded-Proto": "https"}
    with serve(public_url=url) as api:
        api.call("GET", "/api/remote", token=None, headers=headers, expected=401)
        result = api.call("GET", "/api/remote", headers=headers)
        assert result["mode"] == "proxy" and result["port"] == api.address[1]
        assert result["origin"] == url and result["public_url"] == url and result["https"]
        assert result["qr"] == qr.svg_uri(url + "/#token=" + api.token)
        image = base64.b64decode(result["qr"].split(",")[1], validate=True)
        assert image.startswith(b"<svg ") and api.token.encode() not in image
        assert b"script" not in image and b"href" not in image
        status = api.call("GET", "/api/state", headers=headers)
        assert status["remote"] and status["secure"]
        direct = api.state()
        assert direct["remote"] and not direct["secure"]
        for invalid in ({"Host": "another.ts.net"}, {"Origin": "http://" + host},
                        {"Origin": "https://another.ts.net"}, {"X-Forwarded-Proto": "http"}):
            api.call("GET", "/api/state", headers=headers | invalid, expected=403)


@pytest.mark.parametrize("forwarded", ["Forwarded", "X-Forwarded-Host",
                                       "X-Forwarded-For", "X-Forwarded-Proto"])
def test_unconfigured_proxy_rejected_even_with_local_host(api, forwarded):
    api.call("GET", "/api/state", headers={forwarded: "https"}, expected=403)
