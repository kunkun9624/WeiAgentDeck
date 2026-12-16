"""Task templates, managed workspace directories and model price estimates."""
from __future__ import annotations

import json
import re
import stat
import time
from pathlib import Path

from .security import redact


BUILTIN_TEMPLATES = [
    {"id": "bugfix", "name": "定位并修复 Bug",
     "prompt": "先复现问题，定位根因，增加回归测试，再做最小修复。不要修改无关文件。"},
    {"id": "review", "name": "代码审查",
     "prompt": "审查当前变更，优先报告正确性、安全性和回归风险。只报告可验证的问题。"},
    {"id": "tests", "name": "补充测试",
     "prompt": "梳理关键路径和边界条件，补充可重复的自动化测试，不改动生产逻辑。"},
    {"id": "docs", "name": "更新文档",
     "prompt": "检查实现与现有文档的差异，更新使用说明和必要示例。"},
]

# Optional local estimates in USD per million tokens. These are not live quotes.
# Standard uncached text, checked on 2026-12-16. Legacy examples are kept below.
DEFAULT_PRICES = {
    # https://developers.openai.com/api/docs/models/gpt-5.4-mini
    "gpt-5.4-mini": {"input": 0.75, "output": 4.50},
    # https://platform.claude.com/docs/en/models/sonnet-5-5/overview
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0},
    # https://ai.google.dev/gemini-api/docs/pricing
    "gemini-3.5-flash": {"input": 1.5, "output": 9.0},
    # https://docs.x.ai/developers/models/grok-4.3
    "grok-4.3": {"input": 1.25, "output": 2.50},
    # https://api-docs.deepseek.com/quick_start/pricing/ (peak, cache miss)
    "deepseek-flash": {"input": 0.30, "output": 1.20},
    "gpt-4.1": {"input": 2.0, "output": 8.0},
    "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
    "gemini-2.5-flash": {"input": 0.3, "output": 2.5},
    "deepseek-chat": {"input": 0.27, "output": 1.1},
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int, prices=None) -> float | None:
    price = (prices or DEFAULT_PRICES).get(model)
    if not price:
        return None
    return round((input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000, 8)


def label(value: str, what: str) -> str:
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 80
            or not value.isprintable() or redact(value) != value):
        raise ValueError(f"{what}应为 1 至 80 个可见字符，不能含密钥")
    return value.strip()


def template_values(item: dict) -> tuple[str, str]:
    if not isinstance(item, dict) or set(item) - {"id", "name", "prompt"}:
        raise ValueError("请提供模板名称和任务内容")
    name = label(item.get("name"), "模板名称")
    prompt = item.get("prompt")
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 4000:
        raise ValueError("模板内容应为 1 至 4000 个字符")
    prompt = prompt.strip().replace("\r\n", "\n")
    if redact(prompt) != prompt or not all(c.isprintable() or c in "\n\t" for c in prompt):
        raise ValueError("模板不能包含密钥或控制字符")
    return name, prompt


def load_templates(path: Path | None = None) -> list[dict]:
    items = [item.copy() for item in BUILTIN_TEMPLATES]
    if path and Path(path).exists():
        custom = json.loads(Path(path).read_text("utf-8"))
        if not isinstance(custom, list):
            raise ValueError("模板文件格式应为数组")
        for item in custom:
            name, prompt = template_values(item)
            items.append({"id": str(item.get("id", "custom")), "name": name, "prompt": prompt})
    return items


def workspace_record(name: str, path: str) -> dict:
    """Inspect an operator-supplied directory locally. Never expose this via HTTP."""
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise ValueError("工作区目录不存在")
    return {"name": label(name, "工作区名称"), "path": str(p), "updated_at": time.time()}


def check_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"default|[a-f0-9]{32}", value):
        raise ValueError("工作区或对话标识无效")
    return value


def workspace_path(workspace_id: str) -> Path:
    # A display name can never change the location on disk.
    return Path.home() / ".agentdeck" / "workspaces" / check_id(workspace_id)


def redirected(info) -> bool:
    """Reject symlinks and Windows filesystem reparse points (including junctions)."""
    return (stat.S_ISLNK(info.st_mode) or
            bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def ensure_directory(workspace_id: str, *, create: bool) -> Path | None:
    """Check path components on systems without dir_fd or when setting CLI cwd."""
    directory = workspace_path(workspace_id)
    for part in (directory.parent.parent, directory.parent, directory):
        if create:
            part.mkdir(mode=0o700, exist_ok=True)
        try:
            info = part.lstat()
        except FileNotFoundError:
            if create:
                raise
            return None
        if redirected(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("工作区路径必须为真实目录，不允许链接")
    return directory
