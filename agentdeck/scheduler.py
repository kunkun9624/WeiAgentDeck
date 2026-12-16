"""A bounded FIFO worker pool backed by the SQLite task state machine."""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from contextlib import closing, suppress

from .adapters import Adapter, AdapterError, HostedModelAdapter, Session
from .files import FileAdapter, FileSession, parse_document
from .store import Conflict, Store


def _profile(adapter) -> str:
    """Do not replay conversation history or queued messages at a different endpoint."""
    if not isinstance(adapter, HostedModelAdapter):
        return ""
    address = f"{adapter.id}\n{adapter.model}\n{adapter.base_url}"
    return hashlib.sha256(address.encode("utf-8")).hexdigest()[:32]


class Scheduler:
    """Each worker holds one slot until the job exits, including during approval."""

    def __init__(
        self,
        store: Store,
        adapters: dict[str, Adapter],
        concurrency: int = 2,
        approval_timeout: float = 120,
    ):
        if type(concurrency) is not int or not 1 <= concurrency <= 32:
            raise ValueError("并发数必须为 1 至 32 的整数")
        if not math.isfinite(approval_timeout) or approval_timeout <= 0:
            raise ValueError("审批超时必须为正数")
        self.store = store
        self.adapters = adapters
        self.adapters["files"] = FileAdapter()
        self.concurrency = concurrency
        self.approval_timeout = approval_timeout
        # Wake idle workers only for arrivals or shutdown, never for each log line.
        self._ready = threading.Condition()
        self._stopping = False
        self._active: dict[str, Session] = {}
        self._workers: list[threading.Thread] = []
        self._sync_assistants()

    def _sync_assistants(self) -> None:
        self.store.register_assistants([
            {**adapter.info(), "profile_id": _profile(adapter)}
            for adapter in self.adapters.values()
        ])

    def register_adapter(self, adapter) -> None:
        """Add or replace a provider adapter without restarting the queue."""
        with self._ready:
            self.adapters[adapter.id] = adapter
            self._sync_assistants()
            self._ready.notify_all()

    def unregister_adapter(self, adapter_id: str) -> None:
        """Revoke a model for new work while retaining its usage and history."""
        with self._ready:
            if not adapter_id.startswith("model-"):
                raise ValueError("仅支持移除模型助手")
            self.adapters.pop(adapter_id, None)
            self._sync_assistants()
            self._ready.notify_all()

    def start(self) -> None:
        with self._ready:
            if self._workers or self._stopping:
                return
            for n in range(self.concurrency):
                thread = threading.Thread(
                    target=self._worker, name=f"agentdeck-{n + 1}", daemon=True,
                )
                thread.start()
                self._workers.append(thread)

    def stop(self) -> None:
        """Cancel running jobs. Unclaimed tasks stay queued across restarts."""
        with self._ready:
            self._stopping = True
            self._ready.notify_all()
            for task_id in self._active:
                with suppress(Conflict, KeyError):
                    self.cancel(task_id)
        for thread in self._workers:
            thread.join()

    def submit(self, assistant_id: str, prompt: str, parent_id: str | None = None,
               chat_id: str | None = None, workspace_id: str | None = None,
               profile_id: str | None = None) -> dict:
        with self._ready:
            if self._stopping:
                raise Conflict("服务正在关闭")
            if not isinstance(assistant_id, str) or assistant_id not in self.adapters:
                raise ValueError("未知助手，请确认助手已连接")
            adapter = self.adapters[assistant_id]
            profile = _profile(adapter)
            if profile_id is not None and profile_id != profile:
                raise Conflict("模型或服务地址已改变，请选择当前模型新建对话")
            info = adapter.info()
            if not info["enabled"]:
                raise ValueError("请在本机使用 --enable-cli 启用真实助手")
            if not info["installed"]:
                raise ValueError("未找到助手，请检查安装与 PATH")
            if assistant_id == "files":
                if not isinstance(prompt, str):
                    raise ValueError("请先填写文件名和内容")
                parse_document(prompt.replace("\r\n", "\n"))
            task = self.store.create(
                assistant_id, prompt, parent_id=parent_id, chat_id=chat_id,
                workspace_id=workspace_id, profile_id=profile,
            )
            self._ready.notify()
            return task

    def cancel(self, task_id: str) -> None:
        with self._ready:
            self.store.cancel(task_id)
            if session := self._active.get(task_id):
                session.stop()

    def _approve(self, task_id: str, reason: str, command: str, preview_diff: str) -> bool:
        request = self.store.request_approval(
            task_id, reason, command, self.approval_timeout, preview_diff
        )
        while True:
            # Read revision first to avoid missing decisions between lookup and wait.
            revision = self.store.revision
            with self._ready:
                status = self.store.approval(request["id"])["status"]
            if status == "approved":
                return True
            if status == "expired":
                raise AdapterError("审批超时，已自动拒绝")
            if status != "pending":
                return False
            remaining = request["expires_at"] - time.time()
            if remaining > 0:
                self.store.wait(revision, min(remaining, 1.0))

    def _worker(self) -> None:
        while True:
            # No gap between claiming a task and registering its cancellation handle.
            with self._ready:
                if self._stopping:
                    return
                task = self.store.claim()
                if not task:
                    self._ready.wait()
                    continue
                task_id = task["id"]
                try:
                    # Re-check queued jobs after a restart or a PATH change.
                    adapter = self.adapters[task["assistant_id"]]
                    if task["profile_id"] != _profile(adapter):
                        self.store.finish(task_id, "failed", error="模型配置已改变，请确认内容并重新发送")
                        continue
                    session = adapter.start()
                    session.workspace_id = task["workspace_id"]
                    if task["profile_id"]:
                        session.history = self.store.model_history(task_id)
                except (ValueError, KeyError, OSError):
                    self.store.finish(task_id, "failed", error="助手未启用或不可用，请检查本机配置")
                    continue
                self._active[task_id] = session

            try:
                self._execute(task_id, task["prompt"], session)
            finally:
                session.stop()
                with self._ready:
                    self._active.pop(task_id, None)

    def _execute(self, task_id: str, prompt: str, session: Session) -> None:
        def approve(reason: str, command: str) -> bool:
            return self._approve(task_id, reason, command, session.preview_diff)

        try:
            session.send(prompt)
            with closing(session.read_output(approve)) as output:
                for line in output:
                    self.store.log(task_id, line)
            if isinstance(session, FileSession):
                # A cancellation cannot win after a file is already committed.
                with self._ready:
                    if self.store.get(task_id)["status"] != "running":
                        return
                    session.commit()
                    self.store.log(task_id, f"已保存 {session.filename}。")
                    self.store.finish(task_id, "completed", diff=session.diff)
                return
            self.store.finish(
                task_id, "completed", diff=session.diff, tokens=session.tokens, cost=session.cost,
            )
            return
        except AdapterError as exc:
            message = str(exc)
        except (Conflict, KeyError):
            # A cancelled task can be deleted while its process is being reaped.
            return
        except Exception as exc:
            # Never include prompt, argv or captured output in terminal tracebacks.
            logging.error("AgentDeck worker error (%s)", type(exc).__name__)
            message = "助手执行异常，请检查本机配置"
        with suppress(Conflict, KeyError):
            self.store.finish(task_id, "failed", error=message)
