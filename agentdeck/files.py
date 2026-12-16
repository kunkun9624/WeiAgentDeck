"""Review one small UTF-8 document in a managed workspace before saving it."""
from __future__ import annotations

import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from .adapters import AdapterError, Approve, Session, unified_diff
from .security import redact
from .workspace import ensure_directory, redirected, workspace_path

_MAX_BYTES = 32 * 1024
_FILENAME = re.compile(r"[\w-][\w. -]{0,79}\.(?:md|txt|json|csv)", re.IGNORECASE)
_DEVICE = re.compile(r"CON|PRN|AUX|NUL|(?:COM|LPT)[0-9¹²³]", re.IGNORECASE)
_CHANGED = "文件在预览后发生变化。未写入，请重新提交并核对差异。"


def _invalid_number(value: str):
    raise ValueError("无效数字")


def parse_document(prompt: str) -> tuple[str, str]:
    """First line is a filename, remaining text is the exact proposed replacement."""
    name, _, content = prompt.partition("\n")
    if (not _FILENAME.fullmatch(name) or _DEVICE.fullmatch(name.split(".")[0].rstrip())
            or len(name.encode("utf-8")) > 240 or not content.strip()):
        raise ValueError("第一行填文件名，如 笔记.md，换行输入全文。仅支持 .md、.txt、.json、.csv，不含路径。")
    if name.lower().endswith(".json"):
        try:
            json.loads(content, parse_constant=_invalid_number)
        except (ValueError, RecursionError):
            raise ValueError("请检查 JSON 的引号、逗号和括号，再试一次。") from None
    return name, content


@contextmanager
def _directory(workspace_id: str, *, create: bool):
    """Yield (prefix, dir_fd) or None. Never follow a user-swappable link on POSIX."""
    if os.name != "posix":
        directory = ensure_directory(workspace_id, create=create)
        yield (directory, None) if directory is not None else None
        return
    path = workspace_path(workspace_id)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.parents[2], flags)
    try:
        for part in (path.parent.parent.name, path.parent.name, path.name):
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                new_fd = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            os.close(fd)
            fd = new_fd
        yield ("", fd)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class _Snapshot:
    device: int
    inode: int
    mtime: int
    data: bytes


def _safe_info(info) -> None:
    if redirected(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise AdapterError("只可修改普通文本文件，不能修改目录、链接或设备。")
    if info.st_size > _MAX_BYTES:
        raise AdapterError("文件超过 32 KiB，请在电脑上编辑。")


def _read(directory, filename: str) -> _Snapshot | None:
    if directory is None:
        return None
    prefix, fd = directory
    path = os.path.join(prefix, filename)
    try:
        info = os.stat(path, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    _safe_info(info)
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(path, flags, dir_fd=fd), "rb") as handle:
        current = os.fstat(handle.fileno())
        _safe_info(current)
        data = handle.read(_MAX_BYTES + 1)
        if current.st_size != len(data) or current.st_mtime_ns != os.fstat(handle.fileno()).st_mtime_ns:
            raise AdapterError(_CHANGED)
        return _Snapshot(current.st_dev, current.st_ino, current.st_mtime_ns, data)


def _prepare(snapshot: _Snapshot | None, filename: str, content: str) -> tuple[str, bytes]:
    previous = snapshot.data.decode("utf-8") if snapshot else ""
    normalized = previous.replace("\r\n", "\n")
    if redact(normalized) != normalized or ("\r" in previous and "\n" in previous.replace("\r\n", "")):
        raise AdapterError("原文件可能包含密钥、控制字符或混合换行，请在电脑上检查。")
    patch = unified_diff(normalized, content, filename)
    if not patch:
        raise AdapterError("新内容与原文件相同，无需写入。")
    if "\r\n" in previous:
        content = content.replace("\n", "\r\n")
    return patch, content.encode("utf-8")


def _save(directory, filename: str, before: _Snapshot | None, replacement: bytes) -> None:
    prefix, fd = directory
    temporary = os.path.join(prefix, ".pending-" + secrets.token_hex(16))
    target = os.path.join(prefix, filename)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    temp_fd = os.open(temporary, flags, 0o600, dir_fd=fd)
    try:
        with os.fdopen(temp_fd, "wb") as out:
            out.write(replacement)
            out.flush()
            os.fsync(out.fileno())
        if _read(directory, filename) != before:
            raise AdapterError(_CHANGED)
        if before is None:
            # Both operations fail if another writer created the destination meanwhile.
            if os.name == "posix":
                os.link(temporary, target, src_dir_fd=fd, dst_dir_fd=fd)
            else:
                os.rename(temporary, target)
        else:
            os.replace(temporary, target, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


class FileSession(Session):
    """Prepare and review without side effects. The scheduler serializes commits and cancellation."""

    def _run(self, prompt: str, approve: Approve) -> Iterator[str]:
        self.filename, content = parse_document(prompt)
        yield f"正在检查 {self.filename}"
        try:
            with _directory(self.workspace_id, create=False) as directory:
                self.before = _read(directory, self.filename)
            self.preview_diff, self.replacement = _prepare(self.before, self.filename, content)
        except UnicodeDecodeError:
            raise AdapterError("原文件不是 UTF-8 文本，请在电脑上检查编码。") from None
        except (ValueError, OSError):
            raise AdapterError("无法读取，请检查工作区目录、链接和文件权限。") from None
        action = "新建" if self.before is None else "替换"
        path = workspace_path(self.workspace_id) / self.filename
        yield f"已生成真实差异。批准后将{action} {self.filename}。"
        if not approve(
            f"将{action}磁盘上的文件，写入 {len(self.replacement)} 字节。请先核对差异和路径。",
            f"{action} {path}",
        ):
            raise AdapterError("已拒绝，未写入文件。")
        self._check()

    def commit(self) -> None:
        try:
            with _directory(self.workspace_id, create=True) as directory:
                _save(directory, self.filename, self.before, self.replacement)
        except (ValueError, OSError):
            raise AdapterError("无法写入，请检查工作区是否可写、磁盘空间是否充足。") from None
        self.diff = self.preview_diff


class FileAdapter:
    id = "files"

    def info(self) -> dict:
        return {"id": self.id, "name": "文件助手", "enabled": True, "installed": True, "demo": False}

    def start(self) -> FileSession:
        return FileSession()
