"""Real loopback connections and private, disposable SQLite databases for every test."""

import http.client
import json
import threading
import time
from contextlib import contextmanager

import pytest


TOKEN = "dummy-local-credential-for-testing-01234567"


@pytest.fixture(autouse=True)
def isolated_credentials(monkeypatch, tmp_path):
    """A test run must never open or replace an operator's actual credentials."""
    from agentdeck import vault

    def blocked(*args, **kwargs):
        raise vault.VaultError("系统密钥环在测试中保持隔离")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("AGENTDECK_MASTER_PASSWORD", raising=False)
    monkeypatch.setattr(vault, "_native", blocked)


class Client:
    token = TOKEN

    def __init__(self, address):
        self.address = address

    @contextmanager
    def open(self, method, path, payload=None, *, token=TOKEN, headers=None):
        request_headers = {}
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
            if not isinstance(payload, bytes):
                payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request_headers.update(headers or {})
        conn = http.client.HTTPConnection(*self.address, timeout=5)
        try:
            conn.request(method, path, body=payload, headers=request_headers)
            with conn.getresponse() as response:
                yield response
        finally:
            conn.close()

    def call(self, method, path, payload=None, *, expected=200, **options):
        with self.open(method, path, payload, **options) as response:
            body = response.read()
            assert response.status == expected, (path, response.status, body[:300])
            assert response.headers.get_content_type() == "application/json"
            result = json.loads(body)
            if expected >= 400:
                assert result.get("error")
            return result

    def state(self):
        return self.call("GET", "/api/state")

    def submit(self, prompt="为首页添加欢迎语", assistant_id="demo"):
        body = {"assistant_id": assistant_id, "prompt": prompt}
        return self.call("POST", "/api/tasks", body, expected=201)["id"]

    def detail(self, task_id):
        return self.call("GET", f"/api/tasks/{task_id}")

    def wait(self, task_id, status):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            task = self.detail(task_id)
            if task["status"] == status:
                return task
            if task["status"] in ("failed", "completed", "cancelled"):
                break
            time.sleep(0.01)
        pytest.fail(f"Expected {status}, last state was {task!r}")

    def decide(self, approval_id, decision="approve", expected=200):
        return self.call(
            "POST", f"/api/approvals/{approval_id}", {"decision": decision}, expected=expected
        )


@pytest.fixture
def serve(tmp_path):
    from agentdeck.server import create_server

    @contextmanager
    def run(**overrides):
        settings = {
            "db_path": str(tmp_path / "deck.db"),
            "token": TOKEN,
            "demo_delay": 0.01,
            "approval_timeout": 10,
        }
        server = create_server(**{**settings, **overrides})
        worker = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            yield Client(server.server_address)
        finally:
            server.shutdown()
            worker.join(timeout=3)
            server.server_close()
            assert not worker.is_alive()

    return run


@pytest.fixture
def api(serve):
    with serve() as client:
        yield client
