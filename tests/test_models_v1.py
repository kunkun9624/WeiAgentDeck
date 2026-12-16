import json
import pytest
from agentdeck.models import PROVIDERS, ChatRequest, build_request, parse_sse
from agentdeck.workspace import BUILTIN_TEMPLATES, estimate_cost, load_templates
from agentdeck import vault

def test_provider_catalog_complete():
    assert {"openai","claude","gemini","grok","deepseek","qwen","kimi","glm","doubao","minimax","ollama","custom"} <= set(PROVIDERS)

@pytest.mark.parametrize("provider",["openai","grok","deepseek","qwen","kimi","glm","doubao","minimax","ollama","custom"])
def test_openai_compatible_request(provider):
    base = "https://llm.example.com/v1" if provider == "custom" else None
    url,body,headers=build_request(provider,"sk-test",ChatRequest("m",[{"role":"user","content":"hi"}]), base)
    assert url.endswith("/chat/completions") and body["stream"] is True
    assert "sk-test" in headers["Authorization"]

def test_anthropic_request():
    url,body,headers=build_request("claude","secret",ChatRequest("claude-model",[{"role":"user","content":"hi"}]))
    assert url.endswith("/messages") and headers["x-api-key"]=="secret" and body["stream"]

def test_gemini_request():
    url,body,headers=build_request("gemini","secret",ChatRequest("gemini-model",[{"role":"user","content":"hi"}]))
    assert ":streamGenerateContent?alt=sse" in url and headers["x-goog-api-key"]=="secret"

@pytest.mark.parametrize("provider,line,expected",[
 ("openai",b'data: {"choices":[{"delta":{"content":"hello"}}]}',"hello"),
 ("claude",b'data: {"type":"content_block_delta","delta":{"text":"hello"}}',"hello"),
 ("gemini",b'data: {"candidates":[{"content":{"parts":[{"text":"hello"}]}}]}',"hello"),
])
def test_stream_parser(provider,line,expected):
    assert list(parse_sse(iter([line,b"data: [DONE]"]),provider))==[expected]

def test_templates_and_cost():
    assert len(BUILTIN_TEMPLATES)>=4
    assert estimate_cost("gpt-4.1",1_000_000,1_000_000)==10.0
    assert estimate_cost("unknown",1,1) is None

def test_vault_os_backend_roundtrip(tmp_path, monkeypatch):
    payload={}
    monkeypatch.setattr(vault.platform,"system",lambda:"Linux")
    def native(data,decrypt=False):
        if decrypt: return payload["data"]
        payload["data"]=data
        return b""
    monkeypatch.setattr(vault,"_native",native)
    path=tmp_path/"credentials.bin"
    vault.save(path,{"openai":"sk-secret"})
    assert path.read_bytes()==b"AGD-SECRET-SERVICE"
    assert vault.load(path)=={"openai":"sk-secret"}


def test_hosted_model_adapter_uses_shared_session_contract(monkeypatch):
    from agentdeck import adapters
    def fake_stream(provider,key,request,base_url=None):
        assert provider=="openai" and key=="sk-private"
        assert request.messages[0]["content"]=="summarize this"
        yield "summary "
        yield "text"
    monkeypatch.setattr(adapters,"stream_chat",fake_stream)
    adapter=adapters.HostedModelAdapter("openai","sk-private")
    info=adapter.info()
    assert info["id"]=="model-openai" and info["enabled"] and "sk-private" not in str(info)
    session=adapter.start(); session.send("summarize this")
    assert list(session.read_output(lambda *_: True))==[f"连接模型 · openai / {PROVIDERS['openai'].default_model}","summary ","text","模型响应结束"]
