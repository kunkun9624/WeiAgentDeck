"""Text generation and model discovery for three HTTP wire protocols."""

from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable, Iterator
from urllib.parse import quote, urlencode, urlsplit

from .security import MASK


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    base_url: str
    default_model: str
    protocol: str = "openai"
    key_optional: bool = False


# Starting points only. Operator-specific endpoints and model IDs take precedence.
PROVIDERS = {p.id: p for p in (
    Provider("openai", "OpenAI", "https://api.openai.com/v1", "gpt-5.4-mini"),
    Provider("claude", "Anthropic Claude", "https://api.anthropic.com/v1", "claude-sonnet-5-5", "anthropic"),
    Provider("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-3.5-flash", "gemini"),
    Provider("grok", "xAI Grok", "https://api.x.ai/v1", "grok-4.3"),
    Provider("deepseek", "DeepSeek", "https://api.deepseek.com", "deepseek-flash"),
    Provider("qwen", "通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    Provider("kimi", "Kimi", "https://api.moonshot.cn/v1", "kimi-k2.6"),
    Provider("glm", "智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-5"),
    Provider("doubao", "豆包", "https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-evolving"),
    Provider("minimax", "MiniMax", "https://api.minimaxi.com/v1", "MiniMax-M2.7"),
    Provider("ollama", "Ollama 本地", "http://127.0.0.1:11434/v1", "qwen3", key_optional=True),
    Provider("custom", "OpenAI 兼容自定义", "", "", key_optional=True),
)}


@dataclass
class ChatRequest:
    model: str
    messages: list[dict[str, str]]
    temperature: float | None = None
    max_tokens: int = 4096
    usage: dict[str, int] = field(default_factory=dict, init=False)
    cancelled: Callable[[], bool] | None = field(default=None, repr=False)


class ProviderError(RuntimeError):
    """Only safe, operator-facing messages. Never include upstream raw data."""


_LOCAL = ("localhost", "127.0.0.1", "::1")
_MODEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_@.+:/-]{0,159}")


def validate_model(value: str) -> str:
    if not isinstance(value, str) or not _MODEL.fullmatch(value) or ".." in value:
        raise ValueError("请填写服务商提供的模型 ID，最长 160 个字符，不要包含空格")
    return value


def validate_base(value: str) -> str:
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,500}", value):
            raise ValueError
        url = urlsplit(value)
        if (not url.hostname or url.port == 0 or url.username is not None
                or any(c in value for c in "\\?#") or "%" in url.netloc
                or url.hostname == "example.invalid"
                or url.scheme not in ("http", "https")
                or (url.scheme == "http" and url.hostname not in _LOCAL)):
            raise ValueError
    except ValueError:
        raise ValueError("请填写 HTTPS 服务地址，不含用户名、密码和查询参数。本机可用 http://127.0.0.1:端口/v1") from None
    return value.rstrip("/")


def _headers(provider: Provider, key: str) -> dict:
    if provider.protocol == "gemini":
        return {"x-goog-api-key": key}
    if provider.protocol == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"} if key else {}


def build_request(provider_id: str, api_key: str, request: ChatRequest,
                  base_url: str | None = None) -> tuple[str, dict, dict]:
    if provider_id not in PROVIDERS:
        raise ValueError("未知模型服务商")
    p = PROVIDERS[provider_id]
    base = validate_base(base_url or p.base_url)
    model = validate_model(request.model)
    if not request.messages:
        raise ValueError("请填写消息内容")

    headers = {"Content-Type": "application/json", **_headers(p, api_key)}
    system = "\n".join(m["content"] for m in request.messages if m["role"] == "system")
    turns = [m for m in request.messages if m["role"] != "system"]
    if p.protocol == "gemini":
        model = model.removeprefix("models/")
        url = f"{base}/models/{quote(model, safe='')}:streamGenerateContent?alt=sse"
        contents = [{"role": "model" if m["role"] == "assistant" else "user",
                     "parts": [{"text": m["content"]}]} for m in turns]
        generation = {"maxOutputTokens": request.max_tokens}
        if request.temperature is not None:
            generation["temperature"] = request.temperature
        body = {"contents": contents, "generationConfig": generation}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
    elif p.protocol == "anthropic":
        url = f"{base}/messages"
        body = {"model": model, "messages": turns, "max_tokens": request.max_tokens, "stream": True}
        if system:
            body["system"] = system
    else:
        url = f"{base}/chat/completions"
        body = {"model": model, "messages": request.messages, "stream": True}
        if provider_id == "openai":
            body["max_completion_tokens"] = request.max_tokens
            body["stream_options"] = {"include_usage": True}
        else:
            body["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            body["temperature"] = request.temperature
    return url, body, headers


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Redirects must never forward stored credentials to another origin.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _failure(code: int, discovery: bool) -> ProviderError:
    if code == 401:
        reason = "API Key 无效或已失效，请重新复制完整密钥，确认选对了服务商"
    elif code == 403:
        reason = "访问被拒绝，请检查 API Key、账号权限和可用地区"
    elif code == 402:
        reason = "账号余额不足，请检查服务商控制台的余额和额度"
    elif code == 429:
        reason = "请求过于频繁或已用完额度，请稍后重试并检查配额"
    elif code in (404, 405, 501) and discovery:
        reason = "未找到模型列表接口，请检查服务地址，或手动填入模型 ID"
    elif code == 404:
        reason = "找不到模型或接口，请检查服务地址并从列表重新选择模型"
    elif 300 <= code < 400:
        reason = "服务地址要求跳转，请核对并直接填写最终地址"
    elif code >= 500:
        reason = "模型服务暂时不可用，请稍后重试"
    else:
        reason = "模型服务未接受请求，请核对 API Key、模型 ID 和消息长度"
    return ProviderError(f"{reason}（HTTP {code}）")


@contextmanager
def _open(req, timeout, discovery=False):
    handlers = [_NoRedirect()]
    if urlsplit(req.full_url).hostname in _LOCAL:
        handlers.append(urllib.request.ProxyHandler({}))
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as response:
            yield response
    except urllib.error.HTTPError as exc:
        exc.close()
        raise _failure(exc.code, discovery) from None
    except (OSError, http.client.HTTPException, UnicodeError, ValueError):
        raise ProviderError("无法连接模型服务，请检查网络、服务地址和代理。本地使用 Ollama 时请确认服务已启动") from None


def list_models(provider_id: str, key: str, base_url=None, *, timeout=12) -> list[str]:
    p = PROVIDERS[provider_id]
    base = validate_base(base_url or p.base_url)
    params = {}
    names = {}
    for _ in range(10):
        url = f"{base}/models" + ("?" + urlencode(params) if params else "")
        req = urllib.request.Request(url, headers=_headers(p, key))
        with _open(req, timeout, discovery=True) as response:
            raw = response.read(2_000_001)
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or len(raw) > 2_000_000:
                raise ValueError
            rows = data.get("models" if p.protocol == "gemini" else "data")
            if not isinstance(rows, list):
                raise ValueError
        except (ValueError, RecursionError):
            raise ProviderError("未收到模型列表，请检查 API Key 和服务地址，或手动填入模型 ID") from None
        for row in rows:
            if not isinstance(row, dict):
                continue
            if p.protocol == "gemini":
                methods = row.get("supportedGenerationMethods")
                if methods is not None and (not isinstance(methods, list) or "generateContent" not in methods):
                    continue
                name = row.get("name")
                if isinstance(name, str):
                    name = name.removeprefix("models/")
            else:
                name = row.get("id")
            if isinstance(name, str) and _MODEL.fullmatch(name) and ".." not in name and not (key and key in name):
                names[name] = None
                if len(names) >= 5000:
                    return list(names)
        if p.protocol == "gemini" and data.get("nextPageToken"):
            params = {"pageToken": data["nextPageToken"]}
        elif p.protocol == "anthropic" and data.get("has_more") and data.get("last_id"):
            params = {"after_id": data["last_id"]}
        else:
            break
        if not all(isinstance(v, str) and len(v) <= 2048 for v in params.values()):
            break
    if not names:
        if provider_id == "ollama":
            raise ProviderError("Ollama 暂无模型，请先在电脑上运行 ollama pull qwen3，再刷新列表")
        raise ProviderError("没有找到可用模型，请检查密钥权限或手动填写模型 ID")
    return list(names)


def _usage(obj: dict, provider: str, counts: dict) -> None:
    if provider == "gemini":
        fields = obj.get("usageMetadata") or {}
        incoming, outgoing = fields.get("promptTokenCount"), fields.get("candidatesTokenCount")
        thoughts = fields.get("thoughtsTokenCount", 0)
        if isinstance(outgoing, int) and isinstance(thoughts, int):
            outgoing += thoughts
    elif provider == "claude":
        fields = obj.get("usage") or (obj.get("message") or {}).get("usage") or {}
        incoming, outgoing = fields.get("input_tokens"), fields.get("output_tokens")
    else:
        fields = obj.get("usage") or {}
        incoming, outgoing = fields.get("prompt_tokens"), fields.get("completion_tokens")
    for label, value in (("input", incoming), ("output", outgoing)):
        if type(value) is int and 0 <= value < 1_000_000_000:
            counts[label] = value


def parse_sse(lines: Iterator[bytes], provider_id: str, usage=None) -> Iterator[str]:
    """Read text deltas only. A severed stream may contain a partial answer."""
    finished = emitted = False
    for raw in lines:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            finished = True
            break
        try:
            obj = json.loads(data)
            if obj.get("error") or obj.get("type") == "error":
                raise ProviderError("服务商中止了回复，请检查 API Key、模型权限和剩余额度")
            if usage is not None:
                _usage(obj, provider_id, usage)
            text = ""
            if provider_id == "claude":
                if obj.get("type") == "content_block_delta":
                    text = obj["delta"].get("text")
                finished |= obj.get("type") == "message_stop"
            elif provider_id == "gemini":
                if obj.get("candidates"):
                    choice = obj["candidates"][0]
                    parts = choice.get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    finished |= bool(choice.get("finishReason"))
            elif obj.get("choices"):
                choice = obj["choices"][0]
                text = (choice.get("delta") or {}).get("content")
                finished |= bool(choice.get("finish_reason"))
            if text and not isinstance(text, str):
                raise TypeError
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
            raise ProviderError("模型流格式不正确，请检查服务地址和文本模型兼容性") from None
        if text:
            emitted = True
            yield text
    if not emitted:
        raise ProviderError("没有收到文本，请检查 API Key、模型权限和流式接口是否可用")
    if not finished:
        raise ProviderError("回复传输中断，只收到部分文字，请检查网络后重试")


def _bounded_lines(response, cancelled):
    deadline = time.monotonic() + 600
    remaining = 16 * 1024 * 1024
    while True:
        if cancelled and cancelled():
            raise ProviderError("任务已停止")
        if time.monotonic() > deadline:
            raise ProviderError("等待模型回复超时，请稍后再试")
        raw = response.readline(1_048_577)
        if not raw:
            break
        remaining -= len(raw)
        if len(raw) > 1_048_576 or remaining < 0:
            raise ProviderError("模型回复数据过大，请缩短输入后重试")
        yield raw


def _scrub(chunks, key):
    """Do not echo a key even if an upstream server splits it across deltas."""
    pending = ""
    for chunk in chunks:
        text = pending + chunk
        pending = ""
        if key:
            text = text.replace(key, MASK)
            # Retain only the longest suffix that could start the next match.
            i = text.find(key[0], max(0, len(text) - len(key) + 1))
            while i != -1 and not key.startswith(text[i:]):
                i = text.find(key[0], i + 1)
            if i != -1:
                pending, text = text[i:], text[:i]
        if text:
            yield text
    if pending:
        yield pending


def stream_chat(provider_id: str, api_key: str, request: ChatRequest, *, base_url=None,
                timeout=60) -> Iterator[str]:
    url, body, headers = build_request(provider_id, api_key, request, base_url)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with _open(req, timeout) as response:
        chunks = parse_sse(_bounded_lines(response, request.cancelled), provider_id, request.usage)
        yield from _scrub(chunks, api_key)
