"""Persistent history, accounting and atomic transitions under concurrent access."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from agentdeck.store import Conflict, Store


def database(path):
    db = Store(str(path))
    db.register_assistants([
        {"id": "demo", "name": "演示助手", "demo": True, "enabled": True, "installed": True},
        {"id": "codex", "name": "Codex", "demo": False, "enabled": True, "installed": True},
    ])
    return closing(db)


def test_crash_recovery_preserves_queue_without_repeating_work(tmp_path):
    path = tmp_path / "history.db"
    with database(path) as db:
        running, waiting, queued = [db.create("demo", str(i))["id"] for i in range(3)]
        assert db.claim()["id"] == running
        assert db.claim()["id"] == waiting
        pending = db.request_approval(waiting, "执行操作", "demo", 60)
    with database(path) as db:
        for task in (running, waiting):
            assert db.get(task)["status"] == "failed"
            assert db.get(task)["error"]
        assert db.approval(pending["id"])["status"] != "pending"
        assert db.snapshot()["approvals"] == []
        assert db.claim()["id"] == queued
        assert db.claim() is None


def test_single_claim_and_single_decision_across_threads(tmp_path):
    with database(tmp_path / "history.db") as db, ThreadPoolExecutor(max_workers=4) as pool:
        task = db.create("demo", "only once")["id"]
        barrier = threading.Barrier(4, timeout=5)

        def claim():
            barrier.wait()
            return db.claim()

        claims = [pool.submit(claim) for _ in range(4)]
        assert [row["id"] for job in claims if (row := job.result())] == [task]
        approval = db.request_approval(task, "操作", "demo", 60)
        barrier = threading.Barrier(2, timeout=5)

        def decide(decision):
            barrier.wait()
            try:
                db.decide(approval["id"], decision)
            except Conflict:
                return None
            return decision

        votes = list(pool.map(decide, ("approve", "reject")))
        assert votes.count(None) == 1
        chosen = "approved" if "approve" in votes else "rejected"
        assert db.approval(approval["id"])["status"] == chosen


def test_late_approval_cannot_win_before_scheduler_poll(tmp_path):
    with database(tmp_path / "history.db") as db:
        task = db.create("demo", "timeout")["id"]
        db.claim()
        approval = db.request_approval(task, "操作", "demo", 0.01)
        time.sleep(0.03)
        with pytest.raises(Conflict):
            db.decide(approval["id"], "approve")
        assert db.approval(approval["id"])["status"] == "expired"


def test_aggregate_usage_isolated_by_assistant_and_deleted_with_history(tmp_path):
    with database(tmp_path / "history.db") as db:
        first, second, third = [db.create(key, "usage")["id"] for key in ("demo", "demo", "codex")]
        db.claim()
        db.finish(first, "completed", tokens=40, cost=0.02)
        db.claim()
        db.finish(second, "completed", tokens=60, cost=0.03)
        db.claim()
        db.finish(third, "failed", error="process exited")

        rows = {row["assistant_id"]: row for row in db.snapshot()["usage"]}
        assert rows["demo"]["tasks"] == 2
        assert rows["demo"]["tokens"] == 100
        assert rows["demo"]["cost"] == pytest.approx(0.05)
        assert rows["demo"]["duration"] == pytest.approx(
            sum(db.get(task)["usage"]["duration"] for task in (first, second)), abs=0.01
        )
        assert rows["codex"]["tasks"] == 1
        assert rows["codex"]["tokens"] is rows["codex"]["cost"] is None

        db.delete(first)
        remaining = next(row for row in db.snapshot()["usage"] if row["assistant_id"] == "demo")
        assert remaining["tasks"] == 1 and remaining["tokens"] == 60
        assert remaining["cost"] == pytest.approx(0.03)


def test_cancel_cannot_be_overwritten_by_a_late_finish(tmp_path):
    with database(tmp_path / "history.db") as db:
        task = db.create("demo", "cancel")["id"]
        db.claim()
        db.cancel(task)
        with pytest.raises(Conflict):
            db.finish(task, "completed", tokens=10, cost=0.02)
        assert db.get(task)["status"] == "cancelled"
        assert db.get(task)["usage"]["tasks"] == 1


def test_secrets_scrubbed_before_storage_and_dispatch(tmp_path):
    path = tmp_path / "history.db"
    secret = "abcdefghijklmnop0123456789"
    message = "API_KEY=" + secret
    with database(path) as db:
        task = db.create("demo", message)["id"]
        assert secret not in db.claim()["prompt"]
        db.log(task, message)
        approval = db.request_approval(task, message, message, 60)
        db.decide(approval["id"], "approve")
        db.finish(task, "failed", error=message, diff="+" + message)
        assert secret not in json.dumps(db.get(task))
        assert secret not in json.dumps(db.snapshot())
    assert secret.encode() not in path.read_bytes()
