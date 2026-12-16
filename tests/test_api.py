"""HTTP contract, authentication and event streaming over real local sockets."""

import json
import sys
from urllib.parse import urlencode

import pytest


def test_new_deck(api):
    state = api.state()
    assistants = {row["id"]: row for row in state["assistants"]}
    assert set(assistants) == {"demo", "codex", "gemini", "claude", "files"}
    assert assistants["files"]["enabled"] and not assistants["files"]["demo"]
    assert assistants["demo"]["installed"] and assistants["demo"]["enabled"]
    assert not any(assistants[key]["enabled"] for key in ("codex", "gemini", "claude"))
    assert state["tasks"] == state["approvals"] == []
    assert state["concurrency"] == 2
    assert api.token not in json.dumps(state)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/state"),
        ("GET", "/api/events"),
        ("GET", "/api/tasks"),
        ("POST", "/api/tasks"),
        ("POST", "/api/approvals/missing"),
        ("DELETE", "/api/tasks/missing"),
    ],
)
def test_protected_routes_check_auth_before_lookup(api, method, path):
    api.call(method, path, token=None, expected=401)


def test_expected_authority_and_private_response_headers(api):
    api.call("GET", "/api/state", headers={"Host": "example.invalid"}, expected=403)
    with api.open("GET", "/api/state") as response:
        assert response.status == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "Access-Control-Allow-Origin" not in response.headers
        assert "Set-Cookie" not in response.headers


def test_wrong_token_and_query_token_are_rejected(api, capsys):
    api.call("GET", "/api/state", token="wrong", expected=401)
    api.call("GET", f"/api/state?token={api.token}", token=None, expected=401)
    stdout, stderr = capsys.readouterr()
    assert api.token not in stdout + stderr


def test_no_cross_origin_mutation_even_with_token(api):
    api.call(
        "POST", "/api/tasks", {"assistant_id": "demo", "prompt": "hello"},
        headers={"Origin": "https://example.invalid"}, expected=403,
    )
    assert not api.state()["tasks"]


@pytest.mark.parametrize(
    "payload",
    [
        b'{"invalid"',
        b'{"prompt":"\xff"}',
        [],
        {},
        {"assistant_id": "demo", "prompt": "  \n "},
        {"assistant_id": "demo", "prompt": 42},
        {"assistant_id": "demo", "prompt": "字" * 4001},
        {"assistant_id": ["demo"], "prompt": "test"},
        {"assistant_id": "demo", "prompt": "hello", "command": ["invalid"]},
        {"assistant_id": "other", "prompt": "test"},
        {"assistant_id": "codex", "prompt": "CLI disabled"},
    ],
    ids=[
        "malformed", "bad-utf8", "array", "missing-fields", "blank", "non-string",
        "too-long", "bad-assistant-type", "custom-command", "unknown-assistant", "disabled-assistant",
    ],
)
def test_invalid_submissions_do_not_reach_queue(api, payload):
    api.call("POST", "/api/tasks", payload, expected=400)
    assert not api.state()["tasks"]


def test_post_content_type_and_size_limits(api):
    api.call("POST", "/api/tasks", {}, headers={"Content-Type": "text/plain"}, expected=415)
    api.call("POST", "/api/tasks", b" " * 65537, expected=413)
    assert not api.state()["tasks"]


def test_unknown_ids(api):
    api.call("GET", "/api/tasks/missing", expected=404)
    api.call("DELETE", "/api/tasks/missing", expected=404)
    api.decide("missing", expected=404)


def test_approval_replay_and_illegal_transitions(api):
    task_id = api.submit()
    path = f"/api/tasks/{task_id}"
    pending = api.wait(task_id, "waiting")["approvals"][0]
    assert pending["status"] == "pending"
    assert pending["reason"] and pending["command"]
    assert pending["expires_at"] > pending["created_at"]
    api.call("POST", path + "/retry", {}, expected=409)
    api.call("DELETE", path, expected=409)
    api.decide(pending["id"], "invalid", expected=400)
    assert api.detail(task_id)["status"] == "waiting"
    api.decide(pending["id"], "reject")
    api.decide(pending["id"], expected=409)
    failed = api.wait(task_id, "failed")
    assert failed["error"] and failed["approvals"][0]["status"] == "rejected"
    assert not failed["diff"]
    assert api.state()["approvals"] == []


def test_search_retry_persistence_and_delete(serve):
    with serve() as api:
        original = api.submit("修复深色主题")
        api.decide(api.wait(original, "waiting")["approvals"][0]["id"], "reject")
        api.wait(original, "failed")
        retry = api.call("POST", f"/api/tasks/{original}/retry", {}, expected=201)
        assert retry["id"] != original
        assert retry["parent_id"] == original
        assert retry["prompt"] == "修复深色主题"
        api.decide(api.wait(retry["id"], "waiting")["approvals"][0]["id"])
        result = api.wait(retry["id"], "completed")
    with serve() as api:
        assert api.detail(retry["id"]) == result
        query = urlencode({"q": "深色", "status": "failed"})
        matches = api.call("GET", "/api/tasks?" + query)["tasks"]
        assert [row["id"] for row in matches] == [original]
        assert not api.call("GET", "/api/tasks?q=unrelated")["tasks"]
        api.call("DELETE", f"/api/tasks/{original}")
        api.call("GET", f"/api/tasks/{original}", expected=404)
        assert [row["id"] for row in api.state()["tasks"]] == [retry["id"]]
        assert api.detail(retry["id"])["diff"] == result["diff"]


def _next_revision(response):
    for _ in range(16):
        line = response.readline()
        assert line, "SSE stream ended before the next event"
        if line.startswith(b"data:"):
            return json.loads(line[5:])["revision"]
    pytest.fail("SSE stream did not contain a revision")


def test_sse_sends_snapshot_then_live_updates(api):
    with api.open("GET", "/api/events") as stream:
        assert stream.status == 200
        assert stream.headers.get_content_type() == "text/event-stream"
        initial = _next_revision(stream)
        assert initial == api.state()["revision"]
        task = api.submit()
        revision = _next_revision(stream)
        assert revision > initial
        assert api.state()["revision"] >= revision
        assert api.wait(task, "waiting")["logs"]


def test_sse_announces_intermediate_cli_log_before_exit(serve, tmp_path):
    # A file acts as a latch so the program cannot exit until the live log arrives.
    release = tmp_path / "release"
    script = tmp_path / "live.py"
    script.write_text("""
import pathlib, sys, time
sys.stdin.buffer.read()
print("halfway", flush=True)
while not pathlib.Path(sys.argv[1]).exists():
    time.sleep(0.02)
""", encoding="utf-8")
    commands = {"codex": [sys.executable, str(script), str(release)]}
    with serve(commands=commands, enable_cli=True, task_timeout=10) as api:
        task = api.submit(assistant_id="codex")
        approval = api.wait(task, "waiting")["approvals"][0]
        with api.open("GET", "/api/events") as stream:
            revision = _next_revision(stream)
            api.decide(approval["id"])
            for _ in range(8):
                update = _next_revision(stream)
                assert update > revision
                revision = update
                detail = api.detail(task)
                if any(log["message"] == "halfway" for log in detail["logs"]):
                    assert detail["status"] == "running"
                    break
            else:
                pytest.fail("No CLI log update while the task was running")
            release.touch()
            api.wait(task, "completed")


def test_public_pwa_shell_does_not_embed_session_token(api):
    def asset(path):
        with api.open("GET", path, token=None) as response:
            assert response.status == 200, path
            data = response.read()
            assert data and api.token.encode() not in data
            return data

    assert b"/manifest.webmanifest" in asset("/")
    manifest = json.loads(asset("/manifest.webmanifest"))
    assert manifest["lang"] == "zh-CN" and manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert {"192x192", "512x512"} <= {icon["sizes"] for icon in manifest["icons"]}
    for icon in manifest["icons"]:
        asset(icon["src"])
    for path in ["/sw.js", "/app.js", "/style.css", "/deck.svg"]:
        asset(path)


def test_provider_catalog_templates_and_remote_diagnostics(api):
    providers=api.call("GET","/api/providers")["providers"]
    ids={item["id"] for item in providers}
    assert {"openai","claude","gemini","grok","deepseek","qwen","kimi","glm","doubao","minimax","ollama","custom"} <= ids
    templates=api.call("GET","/api/templates")["templates"]
    assert len(templates)>=4
    remote=api.call("GET","/api/remote")
    assert {"cloudflared","frpc","tailscale","guidance"} <= set(remote)

def test_credentials_never_echo_and_require_valid_provider(api, monkeypatch, tmp_path):
    from agentdeck import server, vault
    saved={}
    monkeypatch.setattr(vault,"load",lambda path:dict(saved))
    def save(path,values):
        saved.update(values)
    monkeypatch.setattr(vault,"save",save)
    api.call("POST","/api/credentials",{"provider":"not-a-provider","api_key":"12345678"},expected=400)
    result=api.call("POST","/api/credentials",{"provider":"openai","api_key":"sk-test-secret"})
    assert result["ok"] and "sk-test-secret" not in json.dumps(result)
    assert result["assistant_id"] == "model-openai"
    assert "model-openai" in {a["id"] for a in api.state()["assistants"]}
    custom=api.call("POST","/api/credentials",{"provider":"custom","api_key":"sk-custom-test","base_url":"https://llm.example.test/v1","model":"custom-model"})
    assert custom["assistant_id"]=="model-custom"
    listed=api.call("GET","/api/credentials")
    assert listed["configured"]==["custom","openai"]
    assert "sk-test-secret" not in json.dumps(listed)


def test_model_stream_endpoint_uses_saved_key_without_echo(serve, monkeypatch):
    from agentdeck import provider_api, vault
    monkeypatch.setattr(vault,"load",lambda path:{"openai":"sk-never-return-this"})
    seen={}
    def fake_stream(provider,key,request,base_url=None):
        seen.update(provider=provider,key=key,model=request.model)
        yield "hello"
        yield " world"
    monkeypatch.setattr(provider_api,"stream_chat",fake_stream)
    payload={"provider":"openai","model":"gpt-test","messages":[{"role":"user","content":"hi"}]}
    with serve() as api, api.open("POST","/api/chat",payload) as response:
        body=response.read().decode()
        assert response.status==200 and response.headers.get_content_type()=="text/event-stream"
    assert '"text":"hello"' in body and '"text":" world"' in body and "[DONE]" in body
    assert seen=={"provider":"openai","key":"sk-never-return-this","model":"gpt-test"}
    assert "sk-never-return-this" not in body


def test_authentication_lockout_after_repeated_failures(api):
    for _ in range(8):
        api.call("GET","/api/state",token="wrong-token",expected=401)
    api.call("GET","/api/state",expected=429)


def test_saved_provider_runs_as_scheduler_assistant(serve, monkeypatch):
    from agentdeck import adapters, vault
    monkeypatch.setattr(vault,"load",lambda path:{"openai":"sk-mock-only"})
    def fake_stream(provider,key,request,base_url=None):
        assert provider=="openai" and key=="sk-mock-only"
        yield "model reply"
    monkeypatch.setattr(adapters,"stream_chat",fake_stream)
    with serve() as api:
        assert "model-openai" in {a["id"] for a in api.state()["assistants"]}
        task=api.submit("summarize a small change","model-openai")
        done=api.wait(task,"completed")
        assert any("model reply" in line["message"] for line in done["logs"])
        assert done["usage"]["estimated"] is True
        assert done["usage"]["tokens"] > 0

def test_audit_records_security_and_approval_events(api):
    api.call("GET","/api/state",token="wrong",expected=401)
    task=api.submit()
    approval=api.wait(task,"waiting")["approvals"][0]
    api.decide(approval["id"],"reject")
    events=api.call("GET","/api/audit")["events"]
    actions={event["action"] for event in events}
    assert "auth.failed" in actions and "approval.reject" in actions
    assert api.token not in json.dumps(events)
