"""Loopback HTTP contracts. These do not require accounts or contact live vendors."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentdeck import vault
from agentdeck.models import PROVIDERS, ChatRequest, ProviderError, build_request, parse_sse, validate_base

KEY = "test-only-token"
BAD = "wrong-only-token"


class ModelServer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, code, contents, mime="application/json"):
        raw = json.dumps(contents).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self):
        key = (self.headers.get("x-goog-api-key") or self.headers.get("x-api-key")
               or self.headers.get("Authorization", "").removeprefix("Bearer "))
        if key not in (KEY, ""):
            self._reply(401, {"error": "Do not echo this credential: " + key})
            return False
        return True

    def do_GET(self):
        self.server.paths.append(self.path)
        if not self._authorized():
            return
        if self.path == "/redirect/models":
            self.send_response(302)
            self.send_header("Location", "/v1/models")
            self.end_headers()
        elif self.path == "/v1/models":
            if self.headers.get("x-goog-api-key"):
                self._reply(200, {"models": [
                    {"name": "models/sample", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/embedding", "supportedGenerationMethods": ["embedContent"]},
                ], "nextPageToken": "page 2"})
            elif self.headers.get("x-api-key"):
                self._reply(200, {"data": [{"id": "sample"}], "has_more": True, "last_id": "sample"})
            else:
                self._reply(200, {"data": [{"id": "sample"}, {"id": "sample"}, {"id": "second:8b"}]})
        elif self.path == "/v1/models?pageToken=page+2":
            self._reply(200, {"models": [{"name": "models/second:8b"}]})
        elif self.path == "/v1/models?after_id=sample":
            self._reply(200, {"data": [{"id": "second:8b"}]})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.posts.append((self.path, body, dict(self.headers.items())))
        if not self._authorized():
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def emit(obj):
            self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
            self.wfile.flush()

        if self.path == "/v1/messages":
            emit({"type": "message_start", "message": {"usage": {"input_tokens": 9}}})
            for part in ["Hello ", "世界"]:
                emit({"type": "content_block_delta", "delta": {"text": part}})
            emit({"type": "message_delta", "usage": {"output_tokens": 4}})
            emit({"type": "message_stop"})
        elif self.path == "/v1/models/sample:streamGenerateContent?alt=sse":
            emit({"candidates": [{"content": {"parts": [{"text": "Hello "}]}}]})
            emit({"candidates": [{"content": {"parts": [{"text": "世界"}]}, "finishReason": "STOP"}],
                  "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 3, "thoughtsTokenCount": 1}})
        elif self.path == "/v1/chat/completions":
            if body["model"] == "echo":
                parts = [KEY[:4], KEY[4:8], KEY[8:]]
            else:
                parts = ["Hello ", "世界"]
            for part in parts:
                emit({"choices": [{"delta": {"content": part}}]})
                if body["model"] == "pause" and part == parts[0]:
                    self.server.first.set()
                    self.server.release.wait(3)
            emit({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
            self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def upstream():
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelServer) as httpd:
        httpd.paths, httpd.posts = [], []
        httpd.first, httpd.release = threading.Event(), threading.Event()
        httpd.base = f"http://127.0.0.1:{httpd.server_port}/v1"
        worker = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            yield httpd
        finally:
            httpd.release.set()
            httpd.shutdown()
            worker.join(timeout=3)


def config(upstream, provider="custom", **extra):
    return {"provider": provider, "base_url": upstream.base, "temporary": True, "model": "sample",
            "api_key": "" if PROVIDERS[provider].key_optional else KEY, **extra}


@pytest.mark.parametrize("provider", PROVIDERS)
def test_list_and_stream_through_queue(provider, api, upstream):
    values = config(upstream, provider)
    assert api.call("POST", "/api/models", values)["models"] == ["sample", "second:8b"]
    assert not api.call("GET", "/api/credentials")["configured"]
    saved = api.call("POST", "/api/credentials", values)
    assert saved["storage"] == "temporary" and saved["assistant_id"] == "model-" + provider
    assert KEY not in json.dumps([saved, api.call("GET", "/api/providers")])
    task = api.submit("Hello", saved["assistant_id"])
    done = api.wait(task, "completed")
    assert [row["message"] for row in done["logs"]][1:-1] == ["Hello ", "世界"]
    assert done["usage"]["tokens"] == 13 and done["usage"]["cost"] is None
    path, body, raw_headers = upstream.posts[0]
    headers = {k.lower(): v for k, v in raw_headers.items()}
    assert KEY not in json.dumps(body) and KEY not in path
    if provider == "claude":
        assert headers["x-api-key"] == KEY and path == "/v1/messages"
    elif provider == "gemini":
        assert headers["x-goog-api-key"] == KEY and "streamGenerateContent" in path
    elif PROVIDERS[provider].key_optional:
        assert "authorization" not in headers
    else:
        assert headers["authorization"] == "Bearer " + KEY
    cleared = api.call("DELETE", "/api/credentials", {"provider": provider})
    assert cleared["configured"] == []
    assert not next(a for a in api.state()["assistants"] if a["id"] == saved["assistant_id"])["enabled"]


def test_wrong_key_is_an_upstream_not_pairing_error(api, upstream):
    values = config(upstream, api_key=BAD)
    result = api.call("POST", "/api/models", values, expected=422)
    assert "API Key" in result["error"] and "401" in result["error"] and BAD not in str(result)
    api.call("POST", "/api/credentials", values)
    task = api.submit("hi", "model-custom")
    failed = api.wait(task, "failed")
    assert "API Key" in failed["error"] and "401" in failed["error"]
    assert BAD not in json.dumps([failed, api.state(), api.call("GET", "/api/audit")])
    payload = {"provider": "custom", "model": "sample", "messages": [{"role": "user", "content": "hi"}]}
    with api.open("POST", "/api/chat", payload) as response:
        body = response.read().decode()
        assert "event: error" in body and "401" in body and BAD not in body


def test_direct_chat_partial_read_before_model_finishes(api, upstream):
    api.call("POST", "/api/credentials", config(upstream))
    payload = {"provider": "custom", "model": "pause", "messages": [{"role": "user", "content": "ask"}]}
    with api.open("POST", "/api/chat", payload) as response:
        assert upstream.first.wait(1)
        assert json.loads(response.readline().decode()[6:]) == {"text": "Hello "}
        assert not upstream.release.is_set()
        upstream.release.set()
        rest = response.read().decode()
        assert "世界" in rest and "[DONE]" in rest


def test_disallow_moving_saved_secret_and_redirects(api, upstream):
    api.call("POST", "/api/credentials", config(upstream, api_key=KEY))
    target = upstream.base.removesuffix("/v1") + "/redirect"
    for endpoint in ("/api/models", "/api/credentials"):
        result = api.call("POST", endpoint, config(upstream, base_url=target), expected=400)
        assert "重新输入" in result["error"]
    result = api.call("POST", "/api/models", config(upstream, base_url=target, api_key=KEY), expected=422)
    assert "跳转" in result["error"]
    assert upstream.paths == ["/redirect/models"]


def test_no_reflected_key_across_chunks(api, upstream):
    api.call("POST", "/api/credentials", config(upstream, api_key=KEY, model="echo"))
    task = api.wait(api.submit("hi", "model-custom"), "completed")
    reply = "".join(row["message"] for row in task["logs"][1:-1])
    assert reply == "[REDACTED]"


@pytest.mark.parametrize("bad", [
    "http://127.0.0.1.example/v1", "http://localhost.bad/v1", "http://localhost@host.test/v1",
    "https://user:secret@host.test", "https://example.com/v1?key=abc", "https://host.test/v1#abc",
    "https://example.com:99999", "https://[invalid", "https://example.com/\nX", "file:///v1",
])
def test_validate_endpoint(bad):
    with pytest.raises(ValueError):
        validate_base(bad)


def test_gemini_separates_system_and_chat_turns():
    request = ChatRequest("models/test", [
        {"role": "system", "content": "system"}, {"role": "user", "content": "ask"},
        {"role": "assistant", "content": "answer"},
    ])
    url, body, _ = build_request("gemini", KEY, request)
    assert url.endswith("/models/test:streamGenerateContent?alt=sse")
    assert body["systemInstruction"] == {"parts": [{"text": "system"}]}
    assert [row["role"] for row in body["contents"]] == ["user", "model"]


@pytest.mark.parametrize("stream", [
    [], [b"data: [DONE]"], [b'data: {"error":{"message":"private"}}'],
    [b'data: {"choices":[{"delta":{"content":"partial"}}]}'], [b"data: {bad}"],
])
def test_empty_and_incomplete_streams_are_errors(stream):
    with pytest.raises(ProviderError) as exc:
        list(parse_sse(iter(stream), "openai"))
    assert "private" not in str(exc.value)


def test_no_keyring_cannot_overwrite_or_save_plaintext(serve, monkeypatch, upstream):
    writes = []

    def locked(path):
        raise vault.VaultError("密钥环已锁定")

    monkeypatch.setattr(vault, "load", locked)
    monkeypatch.setattr(vault, "save", lambda *args: writes.append(args))
    with serve() as api:
        result = api.call("POST", "/api/credentials", config(upstream, temporary=False), expected=503)
        assert "临时" in result["error"] and not writes
        assert api.call("POST", "/api/credentials", config(upstream))["storage"] == "temporary"
        assert not writes


def test_encrypted_restart_and_remove(serve, tmp_path, monkeypatch, upstream):
    pytest.importorskip("cryptography")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("AGENTDECK_MASTER_PASSWORD", "local-test-password-x")
    values = config(upstream, api_key=KEY, temporary=False)
    with serve() as api:
        assert api.call("POST", "/api/credentials", values)["storage"] == "encrypted"
        api.call("POST", "/api/credentials", config(upstream, api_key=BAD))
        assert api.call("POST", "/api/models", {"provider": "custom"}, expected=422)
    path = tmp_path / ".agentdeck" / "credentials.bin"
    data = path.read_bytes()
    assert KEY.encode() not in data and BAD.encode() not in data
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
    with pytest.raises(vault.VaultError):
        vault.load(path, "incorrect-password")
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(vault.VaultError):
        vault.load(path)
    path.write_bytes(data)
    with serve() as api:
        assert api.call("POST", "/api/models", {"provider": "custom"})["models"] == ["sample", "second:8b"]
        task = api.submit("reloaded", "model-custom")
        api.wait(task, "completed")
        assert api.call("DELETE", "/api/credentials", {"provider": "custom"})["configured"] == []
    assert not path.exists()


def test_proxy_client_cannot_redirect_credentials(serve, upstream):
    headers = {"Host": "deck.example.org", "Origin": "https://deck.example.org",
               "X-Forwarded-Proto": "https"}
    with serve(public_url=headers["Origin"]) as api:
        catalog = api.call("GET", "/api/providers", headers=headers)
        assert catalog["secure"] and not catalog["local"]
        for path in ("/api/credentials", "/api/models"):
            api.call("POST", path, config(upstream), headers=headers, expected=403)
            api.call("POST", path, config(upstream), expected=403)
        assert not upstream.paths
        values = {"provider": "openai", "api_key": KEY, "temporary": True}
        api.call("POST", "/api/credentials", values, headers=headers)
        payload = {"assistant_id": "model-openai", "prompt": "Message"}
        api.call("POST", "/api/tasks", payload, expected=403)
        api.call("DELETE", "/api/credentials", {"provider": "openai"}, expected=403)
        api.call("DELETE", "/api/credentials", {"provider": "openai"}, headers=headers)


def test_usage_and_history_on_followup(api, upstream):
    model = "gpt-5.4-mini"
    api.call("POST", "/api/credentials", config(upstream, "openai", model=model))
    previous = api.wait(api.submit("first", "model-openai"), "completed")
    expected = round((9 * 0.75 + 4 * 4.5) / 1_000_000, 8)
    assert previous["usage"]["estimated"] and previous["usage"]["cost"] == expected
    followup = api.call("POST", "/api/tasks", {
        "assistant_id": "model-openai", "prompt": "second", "chat_id": previous["chat_id"],
    }, expected=201)
    api.wait(followup["id"], "completed")
    assert upstream.posts[-1][1]["messages"] == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "Hello 世界"},
        {"role": "user", "content": "second"},
    ]
    stats = next(r for r in api.state()["usage"] if r["assistant_id"] == "model-openai")
    assert stats["tokens"] == 26 and stats["cost"] == expected * 2


def test_many_deltas_do_not_evict_beginning_of_answer():
    from agentdeck.adapters import HostedModelSession
    from agentdeck.store import LOG_LIMIT

    session = HostedModelSession("custom", "", "local", "http://localhost:11434/v1")
    parts = list(session._fragments(iter("a" * 65536)))
    assert "".join(parts) == "a" * 65536
    assert len(parts) + 2 < LOG_LIMIT


def test_invalid_legacy_endpoint_not_exposed_in_catalog(serve, monkeypatch):
    monkeypatch.setattr(vault, "load", lambda _: {
        "openai": KEY, "openai.base_url": "https://host.example/v1?secret=legacy-value",
    })
    with serve() as api:
        catalog = api.call("GET", "/api/providers")
        assert catalog["note"] and "legacy-value" not in json.dumps(catalog)
        assert not api.call("GET", "/api/credentials")["configured"]
        assert all(a["id"] != "model-openai" for a in api.state()["assistants"])
