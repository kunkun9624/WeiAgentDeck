"""Exercise the worker pool via the same public API as the phone client."""

import pytest


def test_demo_progress_approval_patch_and_estimated_usage(api):
    task = api.submit("更新 README")
    detail = api.wait(task, "waiting")
    assert len(detail["logs"]) >= 2
    assert detail["usage"] is None
    assert not detail["diff"]
    assert detail["approvals"] == api.state()["approvals"]
    api.decide(detail["approvals"][0]["id"])
    result = api.wait(task, "completed")
    assert result["approvals"][0]["status"] == "approved"
    assert len(result["logs"]) > len(detail["logs"])
    assert result["created_at"] <= result["started_at"] <= result["finished_at"]
    assert result["diff"].startswith("--- a/README.md\n+++ b/README.md\n@@ ")
    assert "-启动服务后打开网页。" in result["diff"]
    assert "+## 快速开始" in result["diff"]
    usage = result["usage"]
    assert usage["estimated"] and usage["tokens"] > 0 and usage["cost"] > 0
    assert usage["duration"] == pytest.approx(result["finished_at"] - result["started_at"], abs=0.01)


def test_concurrency_limit_and_fifo_after_rejection(api):
    first, second, third, fourth = [api.submit(str(i)) for i in range(4)]
    pending = api.wait(first, "waiting")["approvals"][0]
    api.wait(second, "waiting")
    assert api.detail(third)["status"] == api.detail(fourth)["status"] == "queued"
    assert len(api.state()["approvals"]) == 2
    api.decide(pending["id"], "reject")
    api.wait(first, "failed")
    api.wait(third, "waiting")
    assert api.detail(fourth)["status"] == "queued"


def test_cancel_queued_and_waiting_tasks(serve):
    with serve(concurrency=1) as api:
        first, second, third = [api.submit(str(i)) for i in range(3)]
        pending = api.wait(first, "waiting")["approvals"][0]
        api.call("POST", f"/api/tasks/{second}/cancel", {})
        api.call("POST", f"/api/tasks/{first}/cancel", {})
        api.wait(third, "waiting")
        assert api.wait(second, "cancelled")["started_at"] is None
        assert api.wait(first, "cancelled")["approvals"][0]["status"] == "cancelled"
        api.decide(pending["id"], expected=409)


def test_approval_timeout_is_fail_closed(serve):
    with serve(approval_timeout=0.12) as api:
        task = api.submit()
        failed = api.wait(task, "failed")
        expired = failed["approvals"][0]
        assert expired["status"] == "expired"
        assert failed["error"] and not failed["diff"]
        assert api.state()["approvals"] == []
        api.decide(expired["id"], expected=409)


def test_shutdown_cancels_active_task_and_preserves_queue(serve):
    with serve(concurrency=1) as api:
        first = api.submit("first")
        api.wait(first, "waiting")
        second = api.submit("second")
        assert api.detail(second)["status"] == "queued"
    with serve(concurrency=1) as api:
        assert api.detail(first)["status"] == "cancelled"
        assert api.wait(second, "waiting")["prompt"] == "second"


def test_queued_cli_after_restart_must_still_be_enabled(serve, tmp_path):
    import sys

    marker = tmp_path / "unexpected"
    cmd = {"codex": [sys.executable, "-c", "import sys, pathlib; pathlib.Path(sys.argv[1]).touch()", str(marker)]}
    with serve(commands=cmd, enable_cli=True, concurrency=1) as api:
        api.wait(api.submit(), "waiting")
        second = api.submit(assistant_id="codex")
        assert api.detail(second)["status"] == "queued"
    with serve(commands=cmd) as api:
        assert api.wait(second, "failed")["error"]
        assert not api.state()["approvals"]
    assert not marker.exists()
