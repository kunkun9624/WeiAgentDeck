"""SQLite persistence shared by the HTTP handlers and the scheduler.

One condition protects one connection. Status transitions, associated approvals
and usage records commit together. Observers only wake up *after* a commit.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from os import PathLike

from .security import redact
from .workspace import check_id, label, load_templates, template_values, workspace_path


FINAL = ("completed", "failed", "cancelled")
STATUSES = ("queued", "running", "waiting", *FINAL)
LOG_LIMIT = 2000
_TASK = """SELECT id, assistant_id, prompt, status, created_at, started_at,
                  finished_at, error, parent_id, workspace_id, chat_id, profile_id FROM tasks"""
_SCHEMA = """
CREATE TABLE IF NOT EXISTS templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    prompt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    active INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS single_active ON workspaces(active) WHERE active=1;
INSERT OR IGNORE INTO workspaces(id,name,active) VALUES ('default','默认工作区',1);
CREATE TABLE IF NOT EXISTS assistants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    installed INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    demo INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    assistant_id TEXT NOT NULL REFERENCES assistants(id),
    prompt TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('queued','running','waiting','completed','failed','cancelled')),
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    error TEXT,
    parent_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    diff TEXT NOT NULL DEFAULT '',
    workspace_id TEXT NOT NULL DEFAULT 'default',
    chat_id TEXT NOT NULL DEFAULT 'default',
    profile_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS task_status ON tasks(status);
CREATE INDEX IF NOT EXISTS retries ON tasks(parent_id);
CREATE TABLE IF NOT EXISTS logs (
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    id INTEGER NOT NULL,
    ts REAL NOT NULL,
    message TEXT NOT NULL,
    PRIMARY KEY (task_id, id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    command TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('pending','approved','rejected','expired','cancelled')),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS task_approvals ON approvals(task_id);
CREATE UNIQUE INDEX IF NOT EXISTS pending_per_task
    ON approvals(task_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS usage (
    task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
    assistant_id TEXT NOT NULL REFERENCES assistants(id),
    duration REAL NOT NULL,
    tokens INTEGER,
    cost REAL,
    estimated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS assistant_usage ON usage(assistant_id);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS audit_time ON audit(ts DESC);
"""


class Conflict(Exception):
    """The resource exists but the requested transition is no longer valid."""


class Store:
    def __init__(self, path: str | PathLike[str]):
        self._changed = threading.Condition()
        self._revision = 0
        self._closed = False
        self._previews: dict[str, str] = {}
        self._profiles: dict[str, str] = {}
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=1)
        self._db.row_factory = sqlite3.Row
        try:
            # A second server must not 'recover' this one's in-flight tasks.
            self._db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(_SCHEMA)
            self._upgrade_history()
            self._recover()
        except BaseException:
            self._db.close()
            raise

    def _upgrade_history(self) -> None:
        """Keep pre-chat databases readable. Old tasks belong to the default workspace."""
        with self._db:
            columns = {row["name"] for row in self._db.execute("PRAGMA table_info(tasks)")}
            for field, default in (("workspace_id", "default"), ("chat_id", "default"),
                                   ("profile_id", "")):
                if field not in columns:
                    self._db.execute(
                        f"ALTER TABLE tasks ADD COLUMN {field} TEXT NOT NULL DEFAULT '{default}'"
                    )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS conversation ON tasks"
                "(workspace_id, assistant_id, chat_id, profile_id)"
            )

    def close(self) -> None:
        with self._changed:
            if not self._closed:
                self._closed = True
                self._db.close()
                self._changed.notify_all()

    @property
    def revision(self) -> int:
        with self._changed:
            return self._revision

    def wait(self, revision: int, timeout: float) -> int:
        """Wait for a change, avoiding a lost wakeup between snapshot and wait."""
        with self._changed:
            self._changed.wait_for(
                lambda: self._closed or revision != self._revision, timeout
            )
            return self._revision

    @contextmanager
    def _write(self):
        with self._changed:
            before = self._db.total_changes
            with self._db:
                yield
            if self._db.total_changes != before:
                self._revision += 1
                self._changed.notify_all()

    def _rows(self, sql: str, *args) -> list[dict]:
        return [dict(row) for row in self._db.execute(sql, args)]

    def _one(self, sql: str, *args) -> dict:
        row = self._db.execute(sql, args).fetchone()
        if row is None:
            raise KeyError("记录不存在")
        return dict(row)

    def _recover(self) -> None:
        """Never replay work that may already have changed the filesystem."""
        with self._write():
            for task in self._rows(_TASK + " WHERE status IN ('running','waiting')"):
                # Use the last known activity rather than billing offline time.
                last = self._one(
                    """SELECT MAX(ts) AS ts FROM (
                        SELECT MAX(ts) AS ts FROM logs WHERE task_id=?
                        UNION ALL
                        SELECT MAX(created_at) FROM approvals WHERE task_id=?
                    )""",
                    task["id"], task["id"],
                )["ts"]
                self._end(task, "failed", last or task["started_at"],
                          error="服务意外中断，请检查工作区后再重试")

    def register_assistants(self, assistants: list[dict]) -> None:
        with self._write():
            # Preserve the identity of removed assistants for history and totals.
            self._db.execute("UPDATE assistants SET installed=0, enabled=0")
            self._db.executemany(
                """INSERT INTO assistants (id,name,installed,enabled,demo)
                   VALUES (:id,:name,:installed,:enabled,:demo)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                       installed=excluded.installed, enabled=excluded.enabled,
                       demo=excluded.demo""",
                assistants,
            )
            self._profiles = {a["id"]: a["profile_id"] for a in assistants if a.get("profile_id")}

    def templates(self) -> list[dict]:
        with self._changed:
            return load_templates() + self._rows("SELECT * FROM templates ORDER BY rowid")

    def save_template(self, data: dict) -> dict:
        name, prompt = template_values(data)
        with self._write():
            if "id" in data:
                template_id = check_id(data["id"])
                result = self._db.execute(
                    "UPDATE templates SET name=?, prompt=? WHERE id=?", (name, prompt, template_id)
                )
                if not result.rowcount:
                    raise ValueError("找不到该自定义模板")
            else:
                template_id = uuid.uuid4().hex
                self._db.execute(
                    "INSERT INTO templates(id,name,prompt) VALUES(?,?,?)", (template_id, name, prompt)
                )
            return self._one("SELECT * FROM templates WHERE id=?", template_id)

    def delete_template(self, template_id: str) -> None:
        with self._write():
            result = self._db.execute("DELETE FROM templates WHERE id=?", (check_id(template_id),))
            if not result.rowcount:
                raise ValueError("找不到该自定义模板")

    def _active_workspace(self) -> str:
        return self._one("SELECT id FROM workspaces WHERE active=1")["id"]

    def workspaces(self) -> dict:
        with self._changed:
            rows = self._rows("SELECT id,name FROM workspaces ORDER BY rowid")
            for row in rows:
                row["path"] = str(workspace_path(row["id"]))
            return {"active": self._active_workspace(), "workspaces": rows}

    def add_workspace(self, name: str) -> dict:
        name = label(name, "工作区名称")
        with self._write():
            if self._rows("SELECT id FROM workspaces WHERE name=?", name):
                raise Conflict("已有同名工作区，请换个名称")
            self._db.execute("UPDATE workspaces SET active=0 WHERE active=1")
            self._db.execute(
                "INSERT INTO workspaces(id,name,active) VALUES(?,?,1)", (uuid.uuid4().hex, name)
            )
            return self.workspaces()

    def select_workspace(self, workspace_id: str) -> dict:
        with self._write():
            if not self._rows("SELECT id FROM workspaces WHERE id=?", check_id(workspace_id)):
                raise ValueError("找不到该工作区")
            self._db.execute("UPDATE workspaces SET active=0 WHERE active=1")
            self._db.execute("UPDATE workspaces SET active=1 WHERE id=?", (workspace_id,))
            return self.workspaces()

    def _audit(self, actor: str, action: str, target: str, detail: str) -> None:
        self._db.execute(
            "INSERT INTO audit(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
            (time.time(), redact(str(actor))[:80], redact(str(action))[:80],
             redact(str(target))[:120], redact(str(detail))[:240]),
        )
        self._db.execute("DELETE FROM audit WHERE id NOT IN (SELECT id FROM audit ORDER BY id DESC LIMIT 2000)")

    def audit_event(self, actor: str, action: str, target: str, detail: str = "") -> None:
        with self._write():
            self._audit(actor, action, target, detail)

    def audit_events(self, limit: int = 100) -> list[dict]:
        limit = max(1, min(int(limit), 500))
        with self._changed:
            return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", limit)

    def snapshot(self) -> dict:
        with self._changed:
            assistants = self._rows("SELECT * FROM assistants ORDER BY rowid")
            for assistant in assistants:
                if assistant["id"].startswith("model-"):
                    assistant["profile_id"] = self._profiles.get(assistant["id"], "")
                for key in ("installed", "enabled", "demo"):
                    assistant[key] = bool(assistant[key])
            usage = self._rows(
                """SELECT a.id AS assistant_id, COUNT(u.task_id) AS tasks,
                          COALESCE(SUM(u.duration),0.0) AS duration,
                          COALESCE(SUM(u.tokens),CASE WHEN a.demo THEN 0 END) AS tokens,
                          COALESCE(SUM(u.cost),CASE WHEN a.demo THEN 0.0 END) AS cost,
                          COALESCE(MAX(u.estimated),a.demo) AS estimated
                   FROM assistants a LEFT JOIN usage u ON u.assistant_id=a.id
                   GROUP BY a.rowid ORDER BY a.rowid"""
            )
            for row in usage:
                row["estimated"] = bool(row["estimated"])
            # A short tail for the parallel monitor. Fetch only active slots,
            # never the complete log history on each SSE update.
            tails = {}
            for row in self._rows("SELECT id FROM tasks WHERE status IN ('running', 'waiting')"):
                lines = self._rows(
                    "SELECT ts, substr(message, 1, 256) AS message FROM logs "
                    "WHERE task_id=? ORDER BY id DESC LIMIT 4", row["id"]
                )
                tails[row["id"]] = lines[::-1]
            return {
                **self.workspaces(),
                "tails": tails,
                "tasks": self.tasks(),
                "assistants": assistants,
                "usage": usage,
                "approvals": self._rows(
                    "SELECT * FROM approvals WHERE status='pending' ORDER BY rowid"
                ),
                "revision": self._revision,
            }

    def tasks(self, q: str = "", status: str = "") -> list[dict]:
        if not isinstance(q, str) or (status != "" and status not in STATUSES):
            raise ValueError("无效的搜索条件")
        sql = _TASK + " WHERE 1"
        args = []
        if q:
            sql += " AND (instr(lower(prompt),lower(?)) OR instr(id,lower(?)))"
            args.extend((q, q))
        if status:
            sql += " AND status=?"
            args.append(status)
        with self._changed:
            return self._rows(sql + " ORDER BY rowid DESC", *args)

    def get(self, task_id: str) -> dict:
        with self._changed:
            task = self._one("SELECT * FROM tasks WHERE id=?", task_id)
            task["preview_diff"] = self._previews.get(task_id, "")
            task["logs"] = self._rows(
                "SELECT id,ts,message FROM logs WHERE task_id=? ORDER BY id", task_id
            )
            task["approvals"] = self._rows(
                "SELECT * FROM approvals WHERE task_id=? ORDER BY rowid", task_id
            )
            usage = self._rows(
                """SELECT assistant_id,1 AS tasks,duration,tokens,cost,estimated
                   FROM usage WHERE task_id=?""", task_id
            )
            if usage:
                usage[0]["estimated"] = bool(usage[0]["estimated"])
            task["usage"] = usage[0] if usage else None
            return task

    def _related(self, task_id: str, *, context: bool) -> list[dict]:
        anchor = self._one(
            "SELECT rowid,workspace_id,assistant_id,chat_id,profile_id FROM tasks WHERE id=?", task_id
        )
        sql = ("SELECT id,prompt FROM tasks WHERE workspace_id=:workspace_id AND "
               "assistant_id=:assistant_id AND chat_id=:chat_id AND profile_id=:profile_id")
        if context:
            sql += " AND rowid<:rowid AND status='completed' ORDER BY rowid DESC LIMIT 5"
        else:
            sql += " ORDER BY rowid DESC LIMIT 20"
        return [dict(row) for row in self._db.execute(sql, anchor)]

    def conversation(self, task_id: str) -> list[dict]:
        """Recent turns in display order. The full standalone task stays available."""
        with self._changed:
            turns = []
            budget = 256 * 1024
            for row in self._related(task_id, context=False):
                task = self.get(row["id"])
                size = len(json.dumps(task, ensure_ascii=False).encode("utf-8"))
                if size > budget:
                    if not turns:
                        # Even a long CLI session must leave its latest status visible.
                        task["truncated"] = True
                        task["logs"] = task["logs"][-3:]
                        task["diff"] = ""
                        turns.append(task)
                    break
                budget -= size
                turns.append(task)
            return turns[::-1]

    def model_history(self, task_id: str) -> list[dict]:
        """Only complete exchanges with this exact provider profile may leave the device."""
        with self._changed:
            pairs = []
            budget = 16_000
            for row in self._related(task_id, context=True):
                logs = self._rows("SELECT id,message FROM logs WHERE task_id=? ORDER BY id", row["id"])
                if len(logs) < 3 or logs[0]["id"] != 1 or logs[-1]["message"] != "模型响应结束":
                    break
                reply = "".join(line["message"] for line in logs[1:-1])
                budget -= len(row["prompt"]) + len(reply)
                if budget < 0 or not reply.strip():
                    break
                pairs.append(({"role": "user", "content": row["prompt"]},
                              {"role": "assistant", "content": reply}))
            return [message for pair in reversed(pairs) for message in pair]

    def create(self, assistant_id: str, prompt: str, parent_id: str | None = None, *,
               chat_id: str | None = None, workspace_id: str | None = None,
               profile_id: str = "") -> dict:
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
            raise ValueError("任务描述应为 1 至 4000 个字符")
        if "\x00" in prompt or not isinstance(assistant_id, str):
            raise ValueError("任务参数无效")
        if assistant_id == "files":
            prompt = prompt.replace("\r\n", "\n")
            if redact(prompt) != prompt:
                raise ValueError("请移除文件中的密钥或控制字符，再提交完整内容")
        else:
            prompt = redact(prompt.strip())
        if not prompt.strip() or len(prompt) > 4000:
            raise ValueError("请移除任务描述中的敏感信息")
        with self._write():
            if not self._rows("SELECT id FROM assistants WHERE id=?", assistant_id):
                raise ValueError("未知助手")
            if parent_id is not None:
                parent = self._one(_TASK + " WHERE id=?", parent_id)
                if parent["status"] not in FINAL:
                    raise Conflict("任务尚未结束，不能重试")
                if parent["assistant_id"] != assistant_id or parent["profile_id"] != profile_id:
                    raise Conflict("助手或模型地址已改变，请确认内容并重新发送")
                workspace_id, chat_id = parent["workspace_id"], parent["chat_id"]
            if workspace_id is None:
                workspace_id = self._active_workspace()
            elif not self._rows("SELECT id FROM workspaces WHERE id=?", check_id(workspace_id)):
                raise ValueError("找不到该工作区")
            chat_id = "default" if chat_id is None else check_id(chat_id)
            task_id = uuid.uuid4().hex
            self._db.execute(
                """INSERT INTO tasks (id,assistant_id,prompt,status,created_at,parent_id,
                                      workspace_id,chat_id,profile_id)
                   VALUES (?,?,?,'queued',?,?,?,?,?)""",
                (task_id, assistant_id, prompt, time.time(), parent_id, workspace_id, chat_id, profile_id),
            )
            return self._one(_TASK + " WHERE id=?", task_id)

    def delete(self, task_id: str) -> None:
        with self._write():
            task = self._one(_TASK + " WHERE id=?", task_id)
            if task["status"] not in FINAL:
                raise Conflict("请先停止任务，再删除历史记录")
            self._db.execute("DELETE FROM tasks WHERE id=?", (task_id,))

    def claim(self) -> dict | None:
        with self._write():
            # Serialize model turns in each chat so rapid follow-ups can see the prior reply.
            row = self._db.execute(
                """SELECT q.id FROM tasks q WHERE q.status='queued' AND
                   (q.profile_id='' OR NOT EXISTS (
                       SELECT 1 FROM tasks other
                       WHERE other.workspace_id=q.workspace_id AND other.assistant_id=q.assistant_id
                         AND other.chat_id=q.chat_id AND other.profile_id=q.profile_id
                         AND other.status IN ('running','waiting')
                   )) ORDER BY q.rowid LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE tasks SET status='running', started_at=? WHERE id=?",
                (time.time(), row["id"]),
            )
            return self._one(_TASK + " WHERE id=?", row["id"])

    def log(self, task_id: str, message: str) -> None:
        message = redact(message)
        if len(message) > 8192:
            message = message[:8192] + "… [已截断]"
        with self._write():
            if self._one("SELECT status FROM tasks WHERE id=?", task_id)["status"] in FINAL:
                return
            seq = self._one(
                "SELECT COALESCE(MAX(id),0)+1 AS seq FROM logs WHERE task_id=?", task_id
            )["seq"]
            self._db.execute(
                "INSERT INTO logs(task_id,id,ts,message) VALUES(?,?,?,?)",
                (task_id, seq, time.time(), message),
            )
            if seq > LOG_LIMIT:
                self._db.execute(
                    "DELETE FROM logs WHERE task_id=? AND id<=?", (task_id, seq - LOG_LIMIT)
                )

    def request_approval(self, task_id: str, reason: str, command: str, timeout: float,
                         preview_diff: str = "") -> dict:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("审批超时必须大于零")
        with self._write():
            task = self._one(_TASK + " WHERE id=?", task_id)
            if task["status"] != "running":
                raise Conflict("只能为运行中的任务申请审批")
            now = time.time()
            approval_id = uuid.uuid4().hex
            self._db.execute(
                """INSERT INTO approvals(id,task_id,reason,command,status,created_at,expires_at)
                   VALUES (?,?,?,?,'pending',?,?)""",
                (approval_id, task_id, redact(reason), redact(command), now, now + timeout),
            )
            self._db.execute("UPDATE tasks SET status='waiting' WHERE id=?", (task_id,))
            if preview_diff:
                self._previews[task_id] = redact(preview_diff)
            return self._one("SELECT * FROM approvals WHERE id=?", approval_id)

    def _resolve(self, approval_id: str, decision: str | None = None) -> dict:
        item = self._one("SELECT * FROM approvals WHERE id=?", approval_id)
        if item["status"] != "pending":
            if decision:
                raise Conflict("审批已处理或已失效")
            return item
        if time.time() >= item["expires_at"]:
            item["status"] = "expired"
        elif decision:
            item["status"] = "approved" if decision == "approve" else "rejected"
        else:
            return item
        self._db.execute(
            "UPDATE approvals SET status=? WHERE id=?", (item["status"], approval_id)
        )
        # The worker resumes and either continues or records the failure.
        self._db.execute(
            "UPDATE tasks SET status='running' WHERE id=? AND status='waiting'",
            (item["task_id"],),
        )
        self._previews.pop(item["task_id"], None)
        return item

    def approval(self, approval_id: str) -> dict:
        with self._write():
            return self._resolve(approval_id)

    def decide(self, approval_id: str, decision: str, actor: str = "session") -> None:
        if decision not in ("approve", "reject"):
            raise ValueError("审批操作必须为 approve 或 reject")
        with self._write():
            item = self._resolve(approval_id, decision)
            if item["status"] in ("approved", "rejected"):
                self._audit(actor, "approval." + decision, item["task_id"], "审批状态已更新")
        # Commit expiration before notifying a late caller of the conflict.
        if item["status"] == "expired":
            raise Conflict("审批已超时")

    def _end(self, task: dict, status: str, now: float, error=None, diff="",
             tokens=None, cost=None) -> None:
        task_id = task["id"]
        self._previews.pop(task_id, None)
        self._db.execute(
            "UPDATE approvals SET status='cancelled' WHERE task_id=? AND status='pending'",
            (task_id,),
        )
        self._db.execute(
            "UPDATE tasks SET status=?,finished_at=?,error=?,diff=? WHERE id=?",
            (status, now, error, diff, task_id),
        )
        assistant = self._one(
            "SELECT demo,id FROM assistants WHERE id=?", task["assistant_id"]
        )
        demo = assistant["demo"]
        estimated = bool(demo or assistant["id"].startswith("model-"))
        duration = max(0.0, now - (task["started_at"] or now))
        if demo:
            tokens, cost = tokens or 0, cost or 0.0
        self._db.execute(
            """INSERT INTO usage (task_id,assistant_id,duration,tokens,cost,estimated)
               VALUES (?,?,?,?,?,?)""",
            (task_id, task["assistant_id"], duration, tokens, cost, estimated),
        )

    def cancel(self, task_id: str) -> None:
        with self._write():
            task = self._one(_TASK + " WHERE id=?", task_id)
            if task["status"] in FINAL:
                raise Conflict("任务已结束")
            self._end(task, "cancelled", time.time())

    def finish(self, task_id: str, status: str, error: str | None = None,
               diff: str = "", tokens: int | None = None, cost: float | None = None) -> None:
        if status not in FINAL:
            raise ValueError("无效的结束状态")
        error = redact(error) if error else None
        diff = redact(diff)
        with self._write():
            task = self._one(_TASK + " WHERE id=?", task_id)
            if task["status"] != "running":
                raise Conflict("任务未在运行")
            self._end(task, status, time.time(), error, diff, tokens, cost)
