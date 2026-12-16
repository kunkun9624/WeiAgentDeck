"""The CLI must never silently widen its binding or enable execution."""

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentdeck import config
from agentdeck.__main__ import _announce, _parse_args, _prepare_db, _tls_context
from agentdeck.server import create_server


@pytest.mark.parametrize("address", [
    "0.0.0.0", "::", "8.8.8.8", "172.32.0.1", "169.254.1.2", "100.64.0.1",
    "192.0.2.1", "224.0.0.1", "255.255.255.255", "server.example", "127.1",
])
def test_non_lan_bind_rejected(address):
    with pytest.raises(ValueError):
        config.resolve_host(address)


def test_auto_selects_only_a_bindable_private_address(monkeypatch):
    candidates = ["203.0.113.1", "127.0.0.1", "192.168.1.42"]
    bound = []

    class Probe:
        def __init__(self, *_):
            pass

        def connect(self, addr):
            raise OSError("offline")

        def bind(self, addr):
            bound.append(addr)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(config.socket, "socket", Probe)
    monkeypatch.setattr(config.socket, "gethostbyname_ex", lambda _: ("pc", [], candidates))
    assert config.resolve_host() == "192.168.1.42"
    assert bound == [("192.168.1.42", 0)]
    candidates.pop()
    assert config.resolve_host() == "127.0.0.1"
    assert config.resolve_host("172.31.255.1") == "172.31.255.1"


def test_default_cli_and_database_permissions(tmp_path):
    args = _parse_args([])
    assert not args.enable_cli and not args.no_qr
    assert args.db == Path("~/.agentdeck/agentdeck.sqlite3")
    assert args.concurrency == 2 and args.port == 8765
    assert args.approval_timeout == 120 and args.task_timeout == 900
    assert _tls_context(args) is None
    db = tmp_path / "isolated" / "test.db"
    assert _prepare_db(db) == str(db)
    if os.name == "posix":
        assert stat.S_IMODE(db.stat().st_mode) & 0o077 == 0
        assert stat.S_IMODE(db.parent.stat().st_mode) & 0o077 == 0
    db.write_bytes(b"keep existing contents")
    _prepare_db(db)
    assert db.read_bytes() == b"keep existing contents"


@pytest.mark.parametrize("flags", [
    ["--port", "65536"], ["--concurrency", "0"], ["--concurrency", "33"],
    ["--task-timeout", "0"], ["--approval-timeout", "-1"],
    ["--key", "test.key"], ["--cert", "test.pem"],
])
def test_bad_arguments_fail_before_startup(flags):
    with pytest.raises(SystemExit) as exc:
        _parse_args(flags)
    assert exc.value.code == 2


def test_json_commands_are_strictly_local_and_structured(tmp_path):
    cfg = tmp_path / "commands.json"
    commands = {"codex": ["path with spaces", "exec", "-"]}
    cfg.write_text(json.dumps({"commands": commands}), encoding="utf-8")
    assert config.load_commands(cfg) == commands
    assert config.load_commands(None) == {}
    for invalid in [{"demo": ["x"]}, {"claude": "sh"}, {"gemini": [1]}, {"codex": [""]},
                    {"codex": ["agent", "bad\narg"]}, []]:
        cfg.write_text(json.dumps({"commands": invalid}), encoding="utf-8")
        with pytest.raises(ValueError):
            config.load_commands(cfg)
    cfg.write_text('{"enable_cli": true}', encoding="utf-8")
    with pytest.raises(ValueError):
        config.load_commands(cfg)


def test_pairing_url_uses_fragment_and_rotates_on_restart(capsys):
    tokens = []
    for _ in range(2):
        with create_server() as server:
            tokens.append(server.token)
            _announce(server, _parse_args(["--no-qr"]))
            printed = capsys.readouterr().out
            assert f"http://127.0.0.1:{server.server_port}/#token={server.token}" in printed
            assert len(server.token) == 43 and printed.count(server.token) == 1
            assert "█" not in printed
    assert tokens[0] != tokens[1]


def test_https_qr_pairing(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    server = SimpleNamespace(
        scheme="https", token="A" * 43, tls_context=object(),
        server_address=("192.168.100.200", 65535),
    )
    _announce(server, _parse_args(["--cert", "host.crt", "--key", "host.key"]))
    printed = capsys.readouterr().out
    assert "https://192.168.100.200:65535/#token=" + server.token in printed
    assert "█" in printed


def test_example_commands_match_all_cli_defaults():
    from agentdeck.adapters import DEFAULTS

    path = Path(__file__).resolve().parents[1] / "commands.example.json"
    example = config.load_commands(path)
    assert example == {key: argv for key, (_, argv) in DEFAULTS.items()}


def test_lan_without_private_ipv4_has_an_actionable_fallback(capsys):
    args = _parse_args(["--host", "auto"])
    server = SimpleNamespace(scheme="http", token="A" * 43, tls_context=None,
                             server_address=("127.0.0.1", 8765))
    _announce(server, args)
    terminal = capsys.readouterr().out
    assert "已回退到本机" in terminal and "█" not in terminal


def test_proxy_pairing_url_and_launch_defaults(capsys):
    args = _parse_args(["--public-url", "https://PC.Cat.ts.net:443/", "--no-qr"])
    assert args.host == "127.0.0.1" and not args.open
    assert _parse_args(["--open"]).open
    assert not _parse_args(["--open", "--no-open"]).open
    with create_server(public_url=args.public_url) as server:
        _announce(server, args)
        terminal = capsys.readouterr().out
        assert f"https://pc.cat.ts.net/#token={server.token}" in terminal
        assert "127.0.0.1" not in terminal
    with pytest.raises(SystemExit):
        _parse_args(["--host", "auto", "--public-url", args.public_url])
