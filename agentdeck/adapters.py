"""One short-lived adapter instance per task.

CLI commands are fixed locally. A task can only send UTF-8 text to stdin.
"""

from __future__ import annotations

import difflib
import math
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO, Callable, Iterator

from .config import validate_commands
from .security import MASK, clean_terminal, redact
from .models import ChatRequest, stream_chat, PROVIDERS, ProviderError
from .workspace import ensure_directory, estimate_cost, workspace_path


def unified_diff(before: str, after: str, path: str) -> str:
    """Produce a git-style text patch, preserving missing final newlines."""
    parts = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    )
    return "".join(
        part if part.endswith("\n") else part + "\n\\ No newline at end of file\n"
        for part in parts
    )


_HUNK = re.compile(r"^@@ -\d+(?:,(\d{1,9}))? \+\d+(?:,(\d{1,9}))? @@")


def extract_diff(lines: list[str]) -> str:
    """Collect complete unified hunks printed by the CLI, excluding surrounding logs."""
    patch = []
    i = 0
    while i + 2 < len(lines):
        if not (lines[i].startswith("--- ") and lines[i + 1].startswith("+++ ")):
            i += 1
            continue
        header = lines[i:i + 2]
        i += 2
        while i < len(lines) and (match := _HUNK.match(lines[i])):
            old, new = (int(n or 1) for n in match.groups())
            start = i
            i += 1
            while i < len(lines) and (old or new):
                line = lines[i]
                if line.startswith((" ", "-", "+")):
                    old -= int(line[0] != "+")
                    new -= int(line[0] != "-")
                    if old < 0 or new < 0:
                        break
                elif not line.startswith("\\ No newline"):
                    break
                i += 1
            if old or new:
                break
            if i < len(lines) and lines[i].startswith("\\ No newline"):
                i += 1
            patch.extend(header)
            header = []
            patch.extend(lines[start:i])
    return "".join(line + "\n" for line in patch)


class AdapterError(Exception):
    """A user-facing error, safe to pass to Store for redaction and display."""


Approve = Callable[[str, str], bool]


class Session(ABC):
    """A single task's start → send → read_output → stop lifecycle."""

    def __init__(self) -> None:
        self._stopped = threading.Event()
        self._prompt: str | None = None
        self.diff = ""
        self.preview_diff = ""
        self.workspace_id = "default"
        self.tokens: int | None = None
        self.cost: float | None = None

    def stop(self) -> None:
        """Wake the consumer. It owns subprocess cleanup, including on errors."""
        self._stopped.set()

    def _check(self, delay: float = 0) -> None:
        if self._stopped.wait(delay):
            raise AdapterError("任务已停止")

    def send(self, prompt: str) -> None:
        self._check()
        if self._prompt is not None or not prompt.strip():
            raise ValueError("每次会话须发送一条非空任务")
        self._prompt = prompt

    def read_output(self, approve: Approve) -> Iterator[str]:
        self._check()
        if self._prompt is None:
            raise ValueError("请先发送任务")
        try:
            yield from self._run(self._prompt, approve)
        finally:
            self.stop()

    @abstractmethod
    def _run(self, prompt: str, approve: Approve) -> Iterator[str]:
        """Block on approve(reason, command) before performing sensitive work."""


def _example(prompt: str) -> tuple[str, str, str, str]:
    if "主题" in prompt or "配色" in prompt or any(k in prompt.casefold() for k in ("dark", "theme")):
        return (
            "theme.css",
            "提高文字与深色背景的对比度",
            ":root {\n  --bg: #101418;\n  --text: #576271;\n}\n",
            ":root {\n  --bg: #101418;\n  --text: #e6edf5;\n  --accent: #98acf2;\n}\n",
        )
    if "api" in prompt.casefold() or "健康" in prompt or "health" in prompt.casefold():
        return (
            "app.py",
            "为示例路由添加健康检查",
            'def response(path):\n    return 404, {}\n',
            'def response(path):\n    if path == "/health":\n        return 200, {"ok": True}\n'
            '    return 404, {"error": "not found"}\n',
        )
    return (
        "README.md",
        "为说明文档补充启动命令和连接步骤",
        "# AgentDeck\n\n启动服务后打开网页。\n",
        "# AgentDeck\n\n## 快速开始\n\n1. 在项目目录运行 `python -m agentdeck`。\n"
        "2. 手机连上同一可信 Wi-Fi，扫码打开指挥台。\n",
    )


def demo_preview(prompt: str) -> str:
    """The in-memory patch shown before approval, never a filesystem diff."""
    path, _, before, after = _example(prompt)
    return unified_diff(before, after, path)


class DemoSession(Session):
    """Generate in-memory patches without reading or writing user files."""

    def __init__(self, delay: float):
        super().__init__()
        self.delay = delay

    def _run(self, prompt: str, approve: Approve) -> Iterator[str]:
        path, plan, before, _ = _example(prompt)
        yield "我先在演示工作区里试一下。"
        self._check(self.delay)
        yield f"看过 {path} 了，一共 {len(before.splitlines())} 行。"
        self._check(self.delay)
        yield f"我准备{plan}。"
        self._check(self.delay)
        patch = demo_preview(prompt)
        self.preview_diff = patch
        added = sum(line.startswith("+") for line in patch.splitlines()[2:])
        removed = sum(line.startswith("-") for line in patch.splitlines()[2:])
        yield f"改动 1 个文件，新增 {added} 行，删除 {removed} 行。"
        yield "你可以先看差异，再决定是否批准。"
        if approve(
            f"仅修改内存中的 {path}，不写入磁盘。",
            f"apply_patch {path}  (演示)",
        ) is not True:
            raise AdapterError("审批已拒绝")
        self._check(self.delay)
        yield f"已在演示中更新 {path}。"
        self._check(self.delay)
        self.diff = patch
        self.tokens = 240 + len(prompt) + len(patch)
        self.cost = round(self.tokens * 0.000005, 6)
        yield "演示完成。电脑上的文件没有改动。"


# Output is drained even after reaching the retention limit so the child can exit.
_MAX_LINE = 8192
_MAX_LINES = 2000
_MAX_CHARS = 128 * 1024
_PEM = re.compile(r"-----(BEGIN|END) [A-Z0-9 ]*PRIVATE KEY-----")


def _cli_lines(stream: BinaryIO, stopped: threading.Event) -> Iterator[str]:
    """Remember PEM boundaries across reads, even when an entire line is skipped."""
    in_key = False
    while not stopped.is_set() and (raw := stream.readline(_MAX_LINE + 1)):
        oversized = len(raw) > _MAX_LINE
        private = in_key
        tail = ""
        while raw and not stopped.is_set():
            line = clean_terminal(raw.rstrip(b"\r\n").decode("utf-8", errors="replace"))
            for marker in _PEM.finditer(tail + line):
                in_key = marker[1] == "BEGIN"
                private = True
            if not oversized or raw.endswith(b"\n"):
                break
            tail = line[-128:]  # A marker can span a chunk boundary.
            raw = stream.readline(_MAX_LINE + 1)
        if stopped.is_set():
            return
        if private:
            yield MASK
        elif oversized:
            yield "已省略过长的输出行"
        else:
            yield redact(line)


def _drain(stream: BinaryIO, output: queue.Queue, stopped: threading.Event) -> None:
    """Bound memory and skip overlong lines in their entirety before redaction."""
    def emit(line: str | None) -> None:
        while not stopped.is_set():
            try:
                output.put(line, timeout=0.1)
                break
            except queue.Full:
                pass

    try:
        with stream:
            for line in _cli_lines(stream, stopped):
                emit(line)
    except OSError:
        emit("读取输出时连接中断")
    finally:
        emit(None)


def _feed(stream: BinaryIO, prompt: str, failed: threading.Event) -> None:
    try:
        with stream:
            stream.write(prompt.encode("utf-8"))
    except OSError:
        failed.set()


def _terminate(process: subprocess.Popen) -> None:
    """Stop a POSIX process group, or the direct child on Windows."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                pass
            # Descendants may still hold open the stdin/stdout pipes.
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    process.wait()


class CLISession(Session):
    def __init__(self, argv: tuple[str, ...], timeout: float):
        super().__init__()
        self.argv = argv
        self.timeout = timeout

    def _run(self, prompt: str, approve: Approve) -> Iterator[str]:
        command = subprocess.list2cmdline(self.argv) if os.name == "nt" else shlex.join(self.argv)
        cwd = (os.getcwd() if self.workspace_id == "default"
               else str(workspace_path(self.workspace_id)))
        yield "等待授权启动本地助手，任务将通过标准输入发送"
        if approve(
            f"以当前用户权限在 {cwd} 中运行，可能改动文件、联网或计费。"
            "此处只审批整个进程，无法拦截其内部操作。",
            command,
        ) is not True:
            raise AdapterError("审批已拒绝")
        self._check()
        if self.workspace_id != "default":
            try:
                ensure_directory(self.workspace_id, create=True)
            except (OSError, ValueError):
                raise AdapterError("无法使用该工作区，请检查目录和权限。") from None
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AGENTDECK_")}
        env["NO_COLOR"] = "1"
        deadline = time.monotonic() + self.timeout
        try:
            process = subprocess.Popen(
                self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, cwd=cwd, env=env, shell=False,
                start_new_session=(os.name == "posix"),
            )
        except OSError as exc:
            raise AdapterError("无法启动助手，请检查本机安装和执行权限") from exc

        output: queue.Queue = queue.Queue(maxsize=64)
        failed = threading.Event()
        reader = threading.Thread(
            target=_drain, args=(process.stdout, output, self._stopped), daemon=True,
        )
        writer = threading.Thread(target=_feed, args=(process.stdin, prompt, failed), daemon=True)
        done = False
        try:
            reader.start()
            self._check()
            writer.start()
            yield "助手已启动"
            lines = []
            chars = 0
            truncated = False
            eof = False
            while not eof or process.poll() is None:
                self._check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AdapterError("助手运行超时，已停止")
                if eof:
                    self._check(min(0.05, remaining))
                    continue
                try:
                    line = output.get(timeout=min(0.05, remaining))
                except queue.Empty:
                    continue
                if line is None:
                    eof = True
                elif not truncated:
                    chars += len(line)
                    if len(lines) >= _MAX_LINES or chars > _MAX_CHARS:
                        truncated = True
                        yield "输出已达到保留上限，后续内容将省略"
                    else:
                        lines.append(line)
                        if line.strip():
                            yield line
            done = True
            if process.returncode != 0:
                raise AdapterError(f"助手异常退出，退出码 {process.returncode}")
            writer.join(timeout=0.2)
            if failed.is_set() or writer.is_alive():
                raise AdapterError("助手未完整接收任务输入")
            self.diff = extract_diff(lines)
            yield "助手已正常退出"
        finally:
            self.stop()
            if not done:
                _terminate(process)
            for worker, stream in ((reader, process.stdout), (writer, process.stdin)):
                if worker.ident is None:
                    stream.close()
                else:
                    worker.join(timeout=0.3)


@dataclass(frozen=True)
class Adapter:
    id: str
    name: str
    enabled: bool
    command: tuple[str, ...]
    timeout: float
    demo_delay: float

    def info(self) -> dict:
        demo = self.id == "demo"
        return {
            "id": self.id, "name": self.name, "enabled": self.enabled,
            "installed": demo or shutil.which(self.command[0]) is not None, "demo": demo,
        }

    def start(self) -> Session:
        if not self.enabled:
            raise ValueError(f"{self.name} 未启用，请在本机使用 --enable-cli")
        if self.id == "demo":
            return DemoSession(self.demo_delay)
        executable = shutil.which(self.command[0])
        if executable is None:
            raise ValueError(f"未找到 {self.name}，请检查安装与 PATH")
        return CLISession((os.path.abspath(executable), *self.command[1:]), self.timeout)


class HostedModelSession(Session):
    """Stream replies into the same log and usage records as CLI tasks."""

    def __init__(self, provider_id: str, api_key: str, model: str, base_url: str):
        super().__init__()
        self.provider_id = provider_id
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.history: list[dict[str, str]] = []

    def _fragments(self, stream):
        # Keep the first deltas immediate. Pack long replies into fewer than
        # the SQLite log retention limit, including for one-character deltas.
        buffered = ""
        count = total = 0
        for text in stream:
            self._check()
            total += len(text)
            if total > 262144:
                raise ProviderError("模型回复太长，请要求分段回答")
            buffered += text
            threshold = 1 if count < 512 else (32 if count < 1200 else 384)
            while len(buffered) >= threshold:
                yield buffered[:4096]
                buffered = buffered[4096:]
                count += 1
        if buffered:
            yield buffered

    def _run(self, prompt: str, approve: Approve) -> Iterator[str]:
        yield f"连接模型 · {self.provider_id} / {self.model}"
        messages = [*self.history, {"role": "user", "content": prompt}]
        request = ChatRequest(self.model, messages, cancelled=self._stopped.is_set)
        output_bytes = 0
        try:
            self._check()
            stream = stream_chat(self.provider_id, self.api_key, request, base_url=self.base_url)
            for chunk in self._fragments(stream):
                self._check()
                output_bytes += len(chunk.encode("utf-8"))
                yield chunk
        except ProviderError as exc:
            raise AdapterError(str(exc)) from None
        # Prefer provider counts. UTF-8 bytes/4 is a coarse multilingual fallback.
        input_bytes = sum(len(m["content"].encode("utf-8")) for m in messages)
        incoming = request.usage.get("input", max(1, (input_bytes + 3) // 4))
        outgoing = request.usage.get("output", (output_bytes + 3) // 4)
        self.tokens = incoming + outgoing
        if self.provider_id not in ("ollama", "custom"):
            self.cost = estimate_cost(self.model, incoming, outgoing)
        yield "模型响应结束"


class HostedModelAdapter:
    def __init__(self, provider_id: str, api_key: str, model: str | None = None,
                 base_url: str | None = None):
        p = PROVIDERS[provider_id]
        self.provider_id = provider_id
        self.id = "model-" + provider_id
        self.name = p.name
        self.api_key = api_key
        self.model = model or p.default_model
        self.base_url = base_url or p.base_url

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "enabled": True, "installed": True, "demo": False}

    def start(self) -> Session:
        return HostedModelSession(self.provider_id, self.api_key, self.model, self.base_url)


DEFAULTS = {
    "codex": ("Codex", ["codex", "exec", "-"]),
    "claude": ("Claude Code", ["claude", "-p"]),
    "gemini": ("Gemini CLI", ["gemini", "-p", "Follow the task supplied on standard input."]),
}


def build_adapters(
    commands: dict[str, list[str]], enable_cli: bool = False,
    demo_delay: float = 0.85, task_timeout: float = 900,
) -> dict[str, Adapter]:
    if not math.isfinite(task_timeout) or task_timeout <= 0:
        raise ValueError("运行超时必须为正数")
    if not math.isfinite(demo_delay) or demo_delay < 0:
        raise ValueError("演示延迟须为非负数")
    commands = validate_commands(commands)
    registry = {"demo": Adapter("demo", "演示助手", True, (), task_timeout, demo_delay)}
    for key, (name, default) in DEFAULTS.items():
        argv = commands.get(key, default)
        registry[key] = Adapter(key, name, enable_cli, tuple(argv), task_timeout, demo_delay)
    return registry
