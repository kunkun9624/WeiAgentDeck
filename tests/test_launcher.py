"""Exercise the real launchers from outside the checkout with no pip install."""

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from agentdeck import __version__


ROOT = Path(__file__).resolve().parents[1]
LAUNCHERS = ["start-windows.bat"] if os.name == "nt" else ["start-linux.sh", "start-macos.command"]


def launcher(directory, script):
    path = directory / "scripts" / script
    if os.name == "nt":
        return ["cmd.exe", "/d", "/c", "call", str(path)]
    # Some zip utilities discard executable bits even when present.
    return [str(path)] if os.access(path, os.X_OK) else ["/bin/sh", str(path)]


def private_env(directory):
    return dict(os.environ, CI="true", HOME=str(directory), USERPROFILE=str(directory),
                PYTHONPATH="", PYTHONIOENCODING="utf-8")


@pytest.mark.parametrize("script", LAUNCHERS)
def test_native_launch_and_connection(tmp_path, script):
    # Deliberately include whitespace to cover unquoted paths in launchers.
    checkout = tmp_path / "AgentDeck checkout"
    for directory in ("agentdeck", "scripts"):
        shutil.copytree(ROOT / directory, checkout / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    args = launcher(checkout, script)
    options = dict(cwd=tmp_path, env=private_env(tmp_path), stdin=subprocess.DEVNULL)
    version = subprocess.check_output([*args, "--version"], timeout=12, **options)
    assert version.strip().decode() == f"AgentDeck {__version__}"

    output = tmp_path / "terminal.log"
    with output.open("wb") as stream:
        process = subprocess.Popen(
            [*args, "--no-open", "--host", "127.0.0.1", "--port", "0", "--db", ":memory:"],
            stdout=stream, stderr=subprocess.STDOUT, **options,
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                terminal = output.read_text("utf-8", errors="replace")
                match = re.search(r"^http://127\.0\.0\.1:[0-9]+/#token=[\w-]{43}$",
                                  terminal, re.MULTILINE)
                if match:
                    break
                assert process.poll() is None, terminal
                assert time.monotonic() < deadline, "Timed out waiting for the pairing link"
                time.sleep(0.05)
            url = urlsplit(match[0])
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=5)
            try:
                conn.request("GET", "/api/state", headers={
                    "Authorization": "Bearer " + url.fragment.removeprefix("token=")
                })
                with conn.getresponse() as response:
                    assert response.status == 200
                    state = json.load(response)
                    assert state["version"] == __version__ and not state["remote"]
            finally:
                conn.close()
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                                   capture_output=True, timeout=10)
                else:
                    process.terminate()
            process.wait(timeout=8)


def test_open_after_bind_uses_actual_pairing_url(tmp_path, monkeypatch):
    from agentdeck import __main__ as cli
    from agentdeck.server import DeckServer

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    opened = []
    done = threading.Event()

    def fake_browser(url):
        opened.append(url)
        done.set()
        return True

    def check_active(server, **_):
        assert done.wait(4)
        assert opened == [f"http://127.0.0.1:{server.server_port}/#token={server.token}"]

    monkeypatch.setattr(cli.webbrowser, "open", fake_browser)
    monkeypatch.setattr(DeckServer, "serve_forever", check_active)
    assert cli.main(["--db", ":memory:", "--open", "--port", "0"]) == 0


def test_busy_port_does_not_open_browser_or_print_token(tmp_path):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = str(busy.getsockname()[1])
        proc = subprocess.run(
            [*launcher(ROOT, LAUNCHERS[0]), "--no-open", "--port", port, "--db", ":memory:"],
            cwd=tmp_path, env=private_env(tmp_path), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=12,
        )
    text = proc.stdout.decode("utf-8", errors="replace")
    assert proc.returncode == 1 and "#token=" not in text
    assert port in text and "--port 0" in text


def test_interrupted_dispatch_releases_worker_capacity_once(monkeypatch):
    """Simulate an interruption when the worker already returned its slot."""
    from http.server import ThreadingHTTPServer
    from agentdeck.server import create_server

    def interrupt_after_dispatch(server, connection, address):
        server._release(connection)
        raise KeyboardInterrupt

    monkeypatch.setattr(ThreadingHTTPServer, "process_request", interrupt_after_dispatch)
    with create_server() as server, socket.socket() as connection:
        with pytest.raises(KeyboardInterrupt):
            server.process_request(connection, ("127.0.0.1", 0))
        assert not server._sockets
        assert all(server._slots.acquire(blocking=False) for _ in range(64))
        assert not server._slots.acquire(blocking=False)


def test_signal_is_deferred_to_next_server_turn(monkeypatch):
    import signal
    from agentdeck import __main__ as cli
    from agentdeck.server import DeckServer

    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    calls = []

    def dispatch(server, **_):
        for sig in handlers:
            assert not server.exit_requested
            signal.getsignal(sig)(sig, None)
            calls.append(sig)
            with pytest.raises(KeyboardInterrupt):
                server.service_actions()
            server.exit_requested = False

    monkeypatch.setattr(DeckServer, "serve_forever", dispatch)
    assert cli.main(["--db", ":memory:", "--port", "0"]) == 0
    assert calls == list(handlers)
    assert all(signal.getsignal(sig) == handler for sig, handler in handlers.items())
