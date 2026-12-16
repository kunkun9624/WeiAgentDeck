"""CLI tests launch only a temporary local Python program, never a real assistant."""

import json
import sys
import time

import pytest

from agentdeck.adapters import AdapterError, build_adapters, extract_diff, unified_diff


def test_installation_detection_and_local_opt_in(tmp_path):
    commands = {
        "codex": [sys.executable],
        "claude": [str(tmp_path / "missing-executable")],
    }
    disabled = build_adapters(commands, False, 0.01, 30)
    assert disabled["codex"].info()["installed"]
    assert not disabled["codex"].info()["enabled"]
    assert not disabled["claude"].info()["installed"]
    enabled = build_adapters(commands, True, 0.01, 30)
    assert enabled["codex"].info()["enabled"]
    assert enabled["demo"].info()["demo"]
    with pytest.raises(ValueError):
        enabled["claude"].start()
    with pytest.raises(ValueError):
        disabled["codex"].start()


def test_demo_session_is_single_use_and_stoppable():
    demo = build_adapters({}, demo_delay=0)["demo"]
    session = demo.start()
    with pytest.raises(ValueError):
        list(session.read_output(lambda *_: True))
    session.send("为 API 添加健康检查")
    with pytest.raises(ValueError):
        session.send("second prompt")
    events = session.read_output(lambda *_: True)
    assert next(events)
    session.stop()
    with pytest.raises(AdapterError):
        next(events)
    assert not session.diff


def test_git_style_diff_and_noop():
    assert unified_diff("a\nb\n", "a\nc\n", "src/test.txt") == (
        "--- a/src/test.txt\n+++ b/src/test.txt\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n"
    )
    assert unified_diff("same", "same", "foo") == ""


def test_extract_only_complete_diff_hunks():
    patch = unified_diff("旧", "新", "示例.md")
    assert patch.count("\\ No newline at end of file") == 2
    patch += unified_diff("", "new file\n", "new.txt")
    lines = ["progress", *patch.splitlines(), "done"]
    assert extract_diff(lines) == patch
    assert not extract_diff(["--- a/test", "+++ b/test", "@@ -1 +1 @@", "-partial"])


def command(tmp_path, body, *args):
    script = tmp_path / "模拟 CLI.py"
    script.write_text(body, encoding="utf-8")
    return {"codex": [sys.executable, "-u", str(script), *map(str, args)]}


def test_cli_requires_approval_and_uses_stdin(serve, tmp_path):
    output = tmp_path / "received.txt"
    commands = command(tmp_path, """
import sys
from pathlib import Path
Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())
print("starting", file=sys.stderr)
print("--- a/a.py")
print("+++ b/a.py")
print("@@ -1 +1 @@")
print("-old")
print("+new")
print("done")
""", output)
    with serve(commands=commands, enable_cli=True) as api:
        prompt = "--help | 这是一段文本\n第二行"
        task = api.submit(prompt, assistant_id="codex")
        pending = api.wait(task, "waiting")["approvals"][0]
        assert not output.exists()
        api.decide(pending["id"])
        detail = api.wait(task, "completed")
        assert output.read_bytes() == prompt.encode("utf-8")
        assert any("starting" in row["message"] for row in detail["logs"])
        assert detail["diff"] == unified_diff("old\n", "new\n", "a.py")
        usage = detail["usage"]
        assert usage["assistant_id"] == "codex"
        assert not usage["estimated"]
        assert usage["tokens"] is usage["cost"] is None


def test_rejected_cli_is_never_started(serve, tmp_path):
    marker = tmp_path / "started"
    commands = command(tmp_path, "import sys, pathlib; pathlib.Path(sys.argv[1]).touch()", marker)
    with serve(commands=commands, enable_cli=True) as api:
        task = api.submit(assistant_id="codex")
        api.decide(api.wait(task, "waiting")["approvals"][0]["id"], "reject")
        api.wait(task, "failed")
    assert not marker.exists()


def test_cli_nonzero_exit_and_output_redaction(serve, tmp_path):
    commands = command(tmp_path, """
print("error API_KEY=abcdefghijklmnopqrstuvwxyz")
raise SystemExit(23)
""")
    with serve(commands=commands, enable_cli=True) as api:
        task = api.submit(assistant_id="codex")
        api.decide(api.wait(task, "waiting")["approvals"][0]["id"])
        detail = api.wait(task, "failed")
        assert "23" in detail["error"]
        assert "abcdefghijklmnopqrstuvwxyz" not in json.dumps(detail)
        assert any("error" in row["message"] for row in detail["logs"])


def test_cli_timeout_releases_slot(serve, tmp_path):
    commands = command(tmp_path, "import time; time.sleep(10)")
    with serve(commands=commands, enable_cli=True, concurrency=1, task_timeout=0.25) as api:
        task = api.submit(assistant_id="codex")
        api.decide(api.wait(task, "waiting")["approvals"][0]["id"])
        next_task = api.submit()
        assert api.wait(task, "failed")["error"]
        api.wait(next_task, "waiting")


def test_cancel_running_cli_releases_slot(serve, tmp_path):
    marker = tmp_path / "started"
    commands = command(tmp_path, """
import pathlib, sys, time
pathlib.Path(sys.argv[1]).touch()
time.sleep(10)
""", marker)
    with serve(commands=commands, enable_cli=True, concurrency=1) as api:
        task = api.submit(assistant_id="codex")
        api.decide(api.wait(task, "waiting")["approvals"][0]["id"])
        deadline = time.monotonic() + 4
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists()
        assert api.detail(task)["status"] == "running"
        api.call("POST", f"/api/tasks/{task}/cancel", {})
        api.wait(task, "cancelled")
        api.wait(api.submit(), "waiting")


def test_cli_private_key_body_not_exposed_in_streamed_logs(serve, tmp_path):
    commands = command(tmp_path, """
print("-----BEGIN PRIVATE KEY-----")
print("dummy-sensitive-material")
print("-----END PRIVATE KEY-----")
print("ordinary output")
""")
    with serve(commands=commands, enable_cli=True) as api:
        task = api.submit(assistant_id="codex")
        api.decide(api.wait(task, "waiting")["approvals"][0]["id"])
        result = api.wait(task, "completed")
        assert "dummy-sensitive-material" not in json.dumps(result)
        assert any("ordinary output" in row["message"] for row in result["logs"])


def test_persisted_queue_rechecks_cli_permission_on_restart(serve, tmp_path):
    marker = tmp_path / "unexpected-start"
    commands = command(tmp_path, "import sys, pathlib; pathlib.Path(sys.argv[1]).touch()", marker)
    with serve(concurrency=1, commands=commands, enable_cli=True) as api:
        api.wait(api.submit(), "waiting")
        task = api.submit(assistant_id="codex")
        assert api.detail(task)["status"] == "queued"
    with serve(concurrency=1, commands=commands) as api:
        result = api.wait(task, "failed")
        assert result["error"] and not result["approvals"]
    assert not marker.exists()
