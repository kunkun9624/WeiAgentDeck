"""Exercise the managed workspace, reviewed writes and conversation isolation over HTTP."""
from __future__ import annotations

import os
import sqlite3
import sys
import threading
from contextlib import closing
from pathlib import Path

import pytest

from agentdeck import adapters
from agentdeck.scheduler import Scheduler
from agentdeck.store import Conflict, Store


def folder(api, workspace="default"):
    spaces = api.call("GET", "/api/workspaces")["workspaces"]
    return Path(next(space["path"] for space in spaces if space["id"] == workspace))


def pending(api, prompt):
    task = api.submit(prompt, "files")
    details = api.wait(task, "waiting")
    return task, details["approvals"][0]["id"], details["preview_diff"]


def test_new_document_review_then_exact_utf8_write(api, tmp_path):
    directory = folder(api)
    assert directory == tmp_path / ".agentdeck" / "workspaces" / "default"
    name = "会议 记录.md"
    text = "一行\n\n末行两个空格  \n"
    task, approval, patch = pending(api, name + "\n" + text)
    assert not directory.exists()
    assert patch.startswith("--- a/会议 记录.md\n+++ b/会议 记录.md\n@@ ")
    assert "+末行两个空格  \n" in patch
    assert not api.state()["tasks"][0].get("preview_diff")
    assert api.call("GET", f"/api/tasks/{task}/conversation")["tasks"][0]["preview_diff"] == patch
    api.decide(approval)
    result = api.wait(task, "completed")
    assert not result["preview_diff"] and result["diff"] == patch
    assert (directory / name).read_bytes() == text.encode("utf-8")
    assert [f.name for f in directory.iterdir()] == [name]


def test_edit_reject_cancel_and_approve(api):
    path = folder(api) / "list.csv"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"item,amount\r\ncoffee,2\r\n")
    prompt = "list.csv\nitem,amount\ncoffee,3\n"
    task, approval, preview = pending(api, prompt)
    assert "-coffee,2\n+coffee,3\n" in preview
    api.decide(approval, "reject")
    failed = api.wait(task, "failed")
    assert not failed["preview_diff"] and not failed["diff"]
    assert path.read_bytes().endswith(b",2\r\n")
    task, approval, _ = pending(api, prompt)
    api.call("POST", f"/api/tasks/{task}/cancel", {})
    api.decide(approval, "approve", expected=409)
    assert not api.wait(task, "cancelled")["preview_diff"]
    assert path.read_bytes().endswith(b",2\r\n")
    task, approval, preview = pending(api, prompt)
    api.decide(approval)
    assert api.wait(task, "completed")["diff"] == preview
    assert path.read_bytes() == b"item,amount\r\ncoffee,3\r\n"


def test_approval_expiry_discards_the_preview(serve):
    with serve(approval_timeout=0.15) as api:
        task = api.submit("memo.txt\nhello", "files")
        result = api.wait(task, "failed")
        assert result["approvals"][0]["status"] == "expired"
        assert not result["preview_diff"]
        assert not folder(api).exists()


@pytest.mark.parametrize("prompt", [
    "../x.md\nhi", "C:\\Windows\\x.txt\nhi", "/tmp/test.md\nhi", "nul.txt\nhi",
    "COM1.txt\nhi", "路径/a.md\nhi", ".profile.md\nhi", "setup.py\nhi", "a.md\n ",
    "a.json\n{", "a.json\n[NaN]", "x.md\nAPI_KEY=may-not-be-saved",
])
def test_refuse_unsafe_or_invalid_submissions(api, prompt):
    api.call("POST", "/api/tasks", {"assistant_id": "files", "prompt": prompt}, expected=400)
    assert not api.state()["tasks"]
    assert not folder(api).exists()


@pytest.mark.parametrize("content", [
    b"\x00binary", b"not utf8: \xff", b"x" * (32 * 1024 + 1),
    b"access_key=sample-secret-value", b"mixed\nendings\r\n", b"same",
])
def test_refuse_unreviewable_or_unchanged_document(api, content):
    path = folder(api) / "memo.txt"
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    task = api.submit("memo.txt\nsame", "files")
    result = api.wait(task, "failed")
    assert result["error"] and not result["approvals"] and not result["diff"]
    assert path.read_bytes() == content


def test_two_approved_writes_cannot_clobber_each_other(api):
    a, approval_a, _ = pending(api, "memo.txt\nfirst")
    b, approval_b, _ = pending(api, "memo.txt\nsecond")
    api.decide(approval_a)
    api.wait(a, "completed")
    api.decide(approval_b)
    assert "变化" in api.wait(b, "failed")["error"]
    assert (folder(api) / "memo.txt").read_text("utf-8") == "first"


def test_outside_change_after_preview_aborts_commit(api):
    path = folder(api) / "memo.txt"
    path.parent.mkdir(parents=True)
    path.write_text("first", "utf-8")
    task, approval, _ = pending(api, "memo.txt\nreplacement")
    path.write_text("external edit", "utf-8")
    api.decide(approval)
    assert "变化" in api.wait(task, "failed")["error"]
    assert path.read_text("utf-8") == "external edit"


@pytest.mark.skipif(os.name != "posix", reason="Windows symlink creation requires extra privileges")
@pytest.mark.parametrize("kind", ["directory", "file", "hardlink", "swap"])
def test_block_link_escape(api, tmp_path, kind):
    directory = folder(api)
    outside = tmp_path / "memo.txt"
    outside.write_text("must stay private", "utf-8")
    prompt = "memo.txt\nreplacement"
    if kind == "directory":
        directory.parent.mkdir(parents=True)
        directory.symlink_to(tmp_path, target_is_directory=True)
    else:
        directory.mkdir(parents=True)
        target = directory / "memo.txt"
        if kind == "hardlink":
            os.link(outside, target)
        else:
            if kind == "swap":
                task, approval, _ = pending(api, prompt)
            target.symlink_to(outside)
    if kind == "swap":
        api.decide(approval)
    else:
        task = api.submit(prompt, "files")
    result = api.wait(task, "failed")
    assert "must stay private" not in str(result)
    assert outside.read_text("utf-8") == "must stay private"


def test_queued_and_retried_files_keep_workspace_across_switches(serve):
    with serve(concurrency=1) as api:
        result = api.call("POST", "/api/workspaces", {"name": "移动端"})
        chosen = result["active"]
        assert chosen != "default" and api.state()["active"] == chosen
        api.call("POST", "/api/workspaces", {"name": "移动端"}, expected=409)
        api.call("POST", "/api/workspaces", {"id": "../x"}, expected=400)
        api.call("POST", "/api/workspaces", {"name": "test", "path": "/"}, expected=400)
        block = api.wait(api.submit(), "waiting")
        task = api.submit("进度.txt\n已完成", "files")
        assert api.detail(task)["status"] == "queued"
        api.call("POST", "/api/workspaces", {"id": "default"})
        api.decide(block["approvals"][0]["id"], "reject")
        details = api.wait(task, "waiting")
        assert details["workspace_id"] == chosen
        api.decide(details["approvals"][0]["id"], "reject")
        api.wait(task, "failed")
        retry = api.call("POST", f"/api/tasks/{task}/retry", {}, expected=201)
        assert retry["workspace_id"] == chosen
        approval = api.wait(retry["id"], "waiting")["approvals"][0]
        api.decide(approval["id"])
        api.wait(retry["id"], "completed")
        assert not folder(api).exists()
        assert (folder(api, chosen) / "进度.txt").read_text("utf-8") == "已完成"
        api.call("POST", "/api/workspaces", {"id": chosen})
    with serve() as api:
        assert api.state()["active"] == chosen


def test_selected_workspace_is_cli_cwd_only_after_approval(serve):
    script = "import pathlib,sys; sys.stdin.read(); pathlib.Path('approved.txt').touch()"
    with serve(commands={"codex": [sys.executable, "-c", script]}, enable_cli=True) as api:
        chosen = api.call("POST", "/api/workspaces", {"name": "CLI"})["active"]
        directory = folder(api, chosen)
        task = api.submit("start", "codex")
        approval = api.wait(task, "waiting")["approvals"][0]
        assert str(directory) in approval["reason"] and not directory.exists()
        api.decide(approval["id"])
        api.wait(task, "completed")
        assert (directory / "approved.txt").is_file()


def test_templates_persist_and_builtins_are_immutable(serve):
    with serve() as api:
        builtins = api.call("GET", "/api/templates")["templates"]
        body = {"name": "发布", "prompt": "检查改动\n写发布说明"}
        item = api.call("POST", "/api/templates", body)["template"]
        for bad in ({}, {**body, "name": "   "}, {**body, "prompt": "API_KEY=this-is-secret"},
                    {**body, "id": builtins[0]["id"]}):
            api.call("POST", "/api/templates", bad, expected=400)
        api.call("DELETE", "/api/templates/" + builtins[0]["id"], expected=400)
        item["prompt"] += "，附测试结果"
        assert api.call("POST", "/api/templates", item)["template"] == item
    with serve() as api:
        assert api.call("GET", "/api/templates")["templates"] == builtins + [item]
        api.call("DELETE", "/api/templates/" + item["id"])
        assert api.call("GET", "/api/templates")["templates"] == builtins


def test_context_keeps_chat_model_endpoint_and_workspace_boundaries(api, monkeypatch):
    seen = []

    def stream(provider, key, request, base_url):
        seen.append(request.messages)
        yield "hello "
        yield "world"

    monkeypatch.setattr(adapters, "stream_chat", stream)
    config = {"provider": "custom", "model": "sample", "api_key": "mock-token",
              "base_url": "https://example.test/v1", "temporary": True}
    api.call("POST", "/api/credentials", config)
    body = {"assistant_id": "model-custom", "prompt": "hello", "chat_id": "a" * 32}

    def send(**kwargs):
        res = api.call("POST", "/api/tasks", {**body, **kwargs}, expected=201)
        return api.wait(res["id"], "completed")

    for invalid in ({"chat_id": "bad"}, {"chat_id": []}, {"workspace_id": "f" * 32}):
        api.call("POST", "/api/tasks", {**body, **invalid}, expected=400)
    original = send()
    follow = send(prompt="follow up")
    assert seen[-1] == [{"role": "user", "content": "hello"},
                        {"role": "assistant", "content": "hello world"},
                        {"role": "user", "content": "follow up"}]
    send(chat_id="b" * 32)
    assert len(seen[-1]) == 1
    api.call("POST", "/api/workspaces", {"name": "新空间"})
    send()
    assert len(seen[-1]) == 1
    api.call("POST", "/api/workspaces", {"id": "default"})
    api.call("POST", "/api/credentials", {**config, "model": "different"})
    send()
    assert len(seen[-1]) == 1
    api.call("POST", "/api/credentials", {**config, "base_url": "https://new.example.test/v1"})
    send()
    assert len(seen[-1]) == 1
    api.call("POST", f"/api/tasks/{original['id']}/retry", {}, expected=409)
    history = api.call("GET", f"/api/tasks/{original['id']}/conversation")["tasks"]
    assert history == [original, follow]


def test_fast_followups_wait_for_their_context_and_use_at_most_five_turns(api, monkeypatch):
    ready = threading.Event()
    release = threading.Event()
    seen = []

    def stream(provider, key, request, base_url):
        seen.append(request.messages)
        if len(seen) == 1:
            ready.set()
            assert release.wait(3)
        yield "answer"

    monkeypatch.setattr(adapters, "stream_chat", stream)
    api.call("POST", "/api/credentials", {"provider": "ollama", "temporary": True})
    first = api.submit("question 0", "model-ollama")
    assert ready.wait(3)
    second = api.submit("question 1", "model-ollama")
    assert api.detail(second)["status"] == "queued"
    release.set()
    api.wait(first, "completed")
    api.wait(second, "completed")
    assert len(seen[1]) == 3
    for n in range(2, 7):
        api.wait(api.submit(f"question {n}", "model-ollama"), "completed")
    assert len(seen[-1]) == 11 and seen[-1][0]["content"] == "question 1"


def test_migrate_pre_chat_database_without_losing_old_tasks(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY, assistant_id TEXT, prompt TEXT, status TEXT,
                created_at REAL, started_at REAL, finished_at REAL, error TEXT,
                parent_id TEXT, diff TEXT DEFAULT ''
            );
            INSERT INTO tasks (id,assistant_id,prompt,status,created_at)
            VALUES ('legacy','demo','preserve me','completed',1.0);
        """)
    with closing(Store(path)) as store:
        item = store.conversation("legacy")[0]
        assert item["workspace_id"] == item["chat_id"] == "default"
        assert item["profile_id"] == "" and item["prompt"] == "preserve me"


def test_queue_blocks_unintended_provider_change(serve, monkeypatch):
    calls = []

    def stream(provider, key, request, base_url):
        calls.append(base_url)
        yield "unexpected"

    monkeypatch.setattr(adapters, "stream_chat", stream)
    with serve(concurrency=1) as api:
        config = {"provider": "custom", "model": "sample", "api_key": "mock-token",
                  "base_url": "https://example.test/v1", "temporary": True}
        api.call("POST", "/api/credentials", config)

        def profile():
            return next(a["profile_id"] for a in api.state()["assistants"] if a["id"] == "model-custom")

        first = profile()
        assert first
        blocker = api.wait(api.submit(), "waiting")
        submission = {"prompt": "pending message", "assistant_id": "model-custom", "profile_id": first}
        task = api.call("POST", "/api/tasks", submission, expected=201)["id"]
        assert api.detail(task)["profile_id"] == first
        api.call("POST", "/api/credentials", {**config, "base_url": "https://new.example.test/v1"})
        assert profile() and profile() != first
        api.call("POST", "/api/tasks", submission, expected=409)
        api.decide(blocker["approvals"][0]["id"], "reject")
        assert "模型配置" in api.wait(task, "failed")["error"]
        api.call("DELETE", "/api/credentials", {"provider": "custom"})
        assert profile() == "" and calls == []


def test_stale_client_cannot_post_to_new_model(tmp_path):
    with closing(Store(tmp_path / "deck.db")) as store:
        scheduler = Scheduler(store, {})
        scheduler.register_adapter(adapters.HostedModelAdapter("ollama", "", "first"))
        profile = next(a["profile_id"] for a in store.snapshot()["assistants"]
                       if a["id"] == "model-ollama")
        scheduler.register_adapter(adapters.HostedModelAdapter("ollama", "", "second"))
        with pytest.raises(Conflict):
            scheduler.submit("model-ollama", "stale", profile_id=profile)
        assert store.tasks() == []


def test_conversation_display_limit_preserves_full_task(tmp_path):
    with closing(Store(tmp_path / "history.db")) as store:
        store.register_assistants([{"id": "codex", "name": "Codex", "demo": False,
                                    "enabled": True, "installed": True}])
        for n in range(21):
            item = store.create("codex", f"task {n}")
            store.claim()
            store.finish(item["id"], "completed")
        turns = store.conversation(item["id"])
        assert [t["prompt"] for t in turns] == [f"task {n}" for n in range(1, 21)]
        large = store.create("codex", "long output")["id"]
        store.claim()
        for n in range(12):
            store.log(large, str(n) + "文" * 8000)
        store.finish(large, "completed")
        recent = store.conversation(large)
        assert len(recent) == 1 and recent[0]["truncated"]
        assert len(store.get(large)["logs"]) == 12
