"""Authenticated model configuration, discovery and direct streaming endpoint."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from . import security, vault
from .adapters import HostedModelAdapter
from .models import (
    PROVIDERS, ChatRequest, ProviderError, list_models, stream_chat,
    validate_base, validate_model,
)


def _adapter(provider, values):
    """Never expose unvalidated endpoint metadata from a previous installation."""
    adapter = HostedModelAdapter(provider, values[provider], values.get(provider + ".model"),
                                 values.get(provider + ".base_url"))
    validate_base(adapter.base_url)
    validate_model(adapter.model)
    if (security.redact(adapter.base_url) != adapter.base_url
            or security.redact(adapter.model) != adapter.model
            or (adapter.api_key and not re.fullmatch(r"[!-~]{8,512}", adapter.api_key))
            or not adapter.api_key and not PROVIDERS[provider].key_optional):
        raise ValueError("旧模型配置无效，请在本机重新填写")
    return adapter


class ProviderAPI:
    """Only server memory or the host's protected credential store contains keys."""

    def __init__(self, path: Path | None = None):
        self.path = path or Path.home() / ".agentdeck" / "credentials.bin"
        self.lock = threading.RLock()
        self.temporary = {}
        self.saved = {}
        self.problem = ""
        try:
            self.saved = vault.load(self.path)
        except vault.VaultError as exc:
            # Never silently overwrite a locked or corrupted credential store.
            self.problem = str(exc)
        for provider in PROVIDERS:
            security.protect(self.saved.get(provider, ""))

    def close(self):
        for values in (self.saved, self.temporary):
            for provider in PROVIDERS:
                security.unprotect(values.get(provider, ""))
            values.clear()

    def _values(self, provider):
        return self.temporary if provider in self.temporary else self.saved

    def adapters(self):
        result = {}
        for provider in PROVIDERS:
            values = self._values(provider)
            if provider in values:
                try:
                    adapter = _adapter(provider, values)
                except ValueError:
                    continue
                result[adapter.id] = adapter
        return result

    def _storage(self, provider=None):
        if provider in self.temporary:
            return "temporary"
        return "encrypted" if "AGENTDECK_MASTER_PASSWORD" in os.environ else "system"

    def _catalog(self, secure, local):
        providers = []
        note = self.problem
        active = self.adapters()
        for p in PROVIDERS.values():
            adapter = active.get("model-" + p.id)
            if not adapter and p.id in self._values(p.id):
                note = "部分旧模型配置无效，请在本机重新填写服务地址、模型 ID 和密钥"
            providers.append({
                "id": p.id, "name": p.name, "protocol": p.protocol,
                "configured": adapter is not None, "key_optional": p.key_optional,
                "base_url": adapter.base_url if adapter else p.base_url,
                "model": adapter.model if adapter else p.default_model,
                "default_model": p.default_model, "storage": self._storage(p.id),
            })
        return {"providers": providers, "secure": secure, "local": local, "note": note}

    def _configured(self):
        return sorted(a.provider_id for a in self.adapters().values())

    def _resolve(self, data, provider, local, discovery):
        p = PROVIDERS[provider]
        if set(data) - {"provider", "api_key", "base_url", "model", "temporary"}:
            raise ValueError("模型配置包含无法识别的字段")
        if type(data.get("temporary", False)) is not bool:
            raise ValueError("请选择保存方式")
        values = self._values(provider)
        old_base = values.get(provider + ".base_url", p.base_url).rstrip("/")
        base = validate_base(data.get("base_url", old_base))
        if not local and base != old_base:
            raise PermissionError("请在运行 AgentDeck 的电脑上修改模型服务地址")
        key = data.get("api_key", "")
        if provider in values and not key:
            _adapter(provider, values)
        if not isinstance(key, str) or (key and not re.fullmatch(r"[!-~]{1,512}", key)):
            raise ValueError("请检查 API Key，去掉空格和换行后重试")
        if not key and values.get(provider):
            if base != old_base:
                raise ValueError("更换服务地址时请重新输入 API Key，或先移除旧配置")
            key = values[provider]
        if (key or not p.key_optional) and len(key) < 8:
            raise ValueError("API Key 为空或长度不足，请从服务商控制台复制完整密钥")
        model = "" if discovery else validate_model(data.get("model", values.get(
            provider + ".model", p.default_model)))
        if key and (key in base or key in model):
            raise ValueError("请单独填写 API Key，服务地址和模型 ID 不应包含密钥")
        if security.redact(base) != base or security.redact(model) != model:
            raise ValueError("服务地址和模型 ID 不应包含密钥")
        return HostedModelAdapter(provider, key, model, base)

    def _persist(self, values):
        if self.problem:
            raise vault.VaultError(self.problem)
        vault.save(self.path, values)

    def _change(self, handler, provider, *, adapter=None, temporary=False):
        names = (provider, provider + ".base_url", provider + ".model")
        scheduler = handler.server.scheduler
        if adapter is None:
            if provider in self.saved:
                updated = {k: v for k, v in self.saved.items() if k not in names}
                self._persist(updated)
                security.unprotect(self.saved[provider])
                self.saved = updated
            elif provider not in self.temporary and self.problem:
                raise vault.VaultError(self.problem)
            scheduler.unregister_adapter("model-" + provider)
            action, detail = "credential.removed", "已移除模型配置"
        else:
            values = dict(zip(names, [adapter.api_key, adapter.base_url, adapter.model]))
            if not temporary:
                self._persist({**self.saved, **values})
            target = self.temporary if temporary else self.saved
            security.unprotect(target.get(provider, ""))
            target.update(values)
            security.protect(adapter.api_key)
            scheduler.register_adapter(adapter)
            action = "credential.saved"
            detail = "仅当前进程可用" if temporary else "已加密保存模型配置"
        if not temporary:
            security.unprotect(self.temporary.get(provider, ""))
            for name in names:
                self.temporary.pop(name, None)
        handler.server.store.audit_event(handler.client_address[0], action, provider, detail)
        return {"ok": True, "provider": provider, "assistant_id": "model-" + provider,
                "configured": self._configured(), "storage": self._storage(provider)}

    def handle(self, handler, path, *, secure, local):
        method = handler.command
        respond = handler._json
        if method == "GET":
            with self.lock:
                if path == "/api/providers":
                    return respond(self._catalog(secure, local))
                if path == "/api/credentials":
                    return respond({"configured": self._configured(), "storage": self._storage(),
                                    "note": self.problem or "密钥不会回传给浏览器"})
        if not secure:
            return respond({"error": "配置和调用模型需要本机或可信 HTTPS 连接"}, 403)
        if not (method == "POST" and path in ("/api/models", "/api/chat", "/api/credentials")
                or method == "DELETE" and path == "/api/credentials"):
            return respond({"error": "这个接口不支持该操作"}, 405)
        data = handler._read_json()
        provider = data.get("provider")
        if not isinstance(provider, str) or provider not in PROVIDERS:
            raise ValueError("请选择有效的模型服务商")
        try:
            with self.lock:
                if method == "DELETE":
                    if set(data) != {"provider"}:
                        raise ValueError("只需指定要移除的服务商")
                    return respond(self._change(handler, provider))
                if path == "/api/chat":
                    values = self._values(provider)
                    if provider not in values:
                        raise ValueError("请先在助手设置中连接此服务商")
                    adapter = _adapter(provider, values)
                else:
                    adapter = self._resolve(data, provider, local, path == "/api/models")
                    if path == "/api/credentials":
                        return respond(self._change(handler, provider, adapter=adapter,
                                                    temporary=data.get("temporary", False)))
            # Never block other requests on an upstream model server.
            if path == "/api/models":
                return respond({"models": list_models(provider, adapter.api_key, adapter.base_url)})
            return self._chat(handler, data, adapter)
        except PermissionError as exc:
            return respond({"error": str(exc)}, 403)
        except ProviderError as exc:
            # Upstream authentication errors must not invalidate the local session.
            return respond({"error": str(exc)}, 422)
        except vault.VaultError as exc:
            return respond({"error": f"{exc}。可切换临时模式，仅在本次运行期间使用"}, 503)

    @staticmethod
    def _chat(handler, data, adapter):
        messages = data.get("messages")
        if (set(data) != {"provider", "model", "messages"} or not isinstance(messages, list)
                or not 1 <= len(messages) <= 40
                or any(not isinstance(m, dict) or set(m) != {"role", "content"}
                       or m["role"] not in ("system", "user", "assistant")
                       or not isinstance(m["content"], str)
                       or not 1 <= len(m["content"]) <= 16000 for m in messages)):
            raise ValueError("请检查模型和消息内容")
        model = validate_model(data["model"])
        base = validate_base(adapter.base_url)
        request = ChatRequest(model, messages, cancelled=handler.server.stopping.is_set)
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        try:
            for chunk in stream_chat(adapter.provider_id, adapter.api_key, request, base_url=base):
                payload = json.dumps({"text": chunk}, separators=(",", ":"), ensure_ascii=False)
                handler.wfile.write(f"data: {payload}\n\n".encode())
                handler.wfile.flush()
            handler.wfile.write(b"data: [DONE]\n\n")
        except ProviderError as exc:
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False)
            handler.wfile.write(f"event: error\ndata: {payload}\n\n".encode())
        handler.wfile.flush()
