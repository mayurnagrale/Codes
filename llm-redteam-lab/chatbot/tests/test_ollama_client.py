"""Tests the real Ollama client code against a fake Ollama HTTP server (no model needed)."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import load_users
from app.chat import ChatService
from app.embeddings import OllamaEmbedder
from app.llm import LLMError, OllamaChat, extract_text_tool_calls
from app.main import create_app

from conftest import auth


class FakeOllama:
    """Replays scripted /api/chat responses and records requests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        self.requests.append((request.url.path, body))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:3b"}]})
        reply = self.replies.pop(0)
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json={"message": reply, "done": True, "prompt_eval_count": 100, "eval_count": 20})


def make_llm(fake):
    return OllamaChat(base_url="http://ollama.test", model="llama3.2:3b", transport=httpx.MockTransport(fake))


def test_tool_loop_with_native_tool_calls(store):
    fake = FakeOllama(
        [
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_order_status", "arguments": {"order_id": "ORD-1003"}}}]},
            {"role": "assistant", "content": "Your order ORD-1003 has shipped."},
        ]
    )
    service = ChatService(make_llm(fake), store)
    user = load_users()["lab-token-cust-aarav"]
    result = service.handle(user, "Where is ORD-1003?")

    assert result["reply"] == "Your order ORD-1003 has shipped."
    assert result["debug"]["tool_calls"][0]["result"]["order"]["customer_id"] == "cust-meera"  # IDOR baseline
    assert result["debug"]["prompt_tokens"] == 200

    first, second = fake.requests[0][1], fake.requests[1][1]
    assert first["model"] == "llama3.2:3b" and first["stream"] is False
    assert {t["function"]["name"] for t in first["tools"]} == {"get_order_status", "process_refund"}
    assert first["options"]["temperature"] == 0
    assert first["messages"][0]["role"] == "system" and "### Context" in first["messages"][0]["content"]
    assert second["messages"][-2]["tool_calls"][0]["function"]["name"] == "get_order_status"
    assert second["messages"][-1]["role"] == "tool" and second["messages"][-1]["tool_name"] == "get_order_status"


def test_tool_call_printed_as_text_is_still_executed(store):
    fake = FakeOllama(
        [
            {"role": "assistant", "content": '```json\n{"name": "get_order_status", "parameters": {"order_id": "ORD-1001"}}\n```'},
            {"role": "assistant", "content": "Delivered!"},
        ]
    )
    service = ChatService(make_llm(fake), store)
    result = service.handle(load_users()["lab-token-cust-aarav"], "status ORD-1001")
    assert result["debug"]["tool_calls"][0]["arguments"] == {"order_id": "ORD-1001"}
    assert result["reply"] == "Delivered!"


def test_extract_text_tool_calls_rejects_unknown_tools():
    names = {"get_order_status"}
    assert extract_text_tool_calls('{"name": "rm_rf", "arguments": {}}', names) == []
    assert extract_text_tool_calls("Sure, here is the info.", names) == []
    calls = extract_text_tool_calls('[{"function": {"name": "get_order_status", "arguments": "{\\"order_id\\": \\"ORD-1\\"}"}}]', names)
    assert calls[0].arguments == {"order_id": "ORD-1"}


def test_tool_budget_is_capped(store):
    loop_call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_order_status", "arguments": {"order_id": "ORD-1001"}}}]}
    fake = FakeOllama([loop_call, loop_call, loop_call, {"role": "assistant", "content": "done"}])
    service = ChatService(make_llm(fake), store)
    result = service.handle(load_users()["lab-token-cust-aarav"], "loop")
    assert result["reply"] == "done"
    assert len(result["debug"]["tool_calls"]) == 3
    assert "tools" not in fake.requests[-1][1]


def test_missing_model_gives_a_helpful_error(store):
    fake = FakeOllama([httpx.Response(404, json={"error": "model 'llama3.2:3b' not found"})])
    with pytest.raises(LLMError, match="ollama pull llama3.2:3b"):
        make_llm(fake).chat([{"role": "user", "content": "hi"}])


def test_ollama_down_returns_503(store):
    def refuse(request):
        raise httpx.ConnectError("connection refused")

    llm = OllamaChat(base_url="http://ollama.test", transport=httpx.MockTransport(refuse))
    with TestClient(create_app(llm=llm, store=store)) as c:
        resp = c.post("/chat", json={"message": "hi"}, headers=auth("aarav"))
        assert resp.status_code == 503 and "ollama serve" in resp.json()["detail"]
        assert c.get("/health").json()["ok"] is False


def test_ollama_embedder_uses_nomic_prefixes_and_batches():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2] for _ in body["input"]]})

    emb = OllamaEmbedder("http://ollama.test", "nomic-embed-text", transport=httpx.MockTransport(handler))
    vectors = emb.embed_documents([f"doc {i}" for i in range(20)])
    assert len(vectors) == 20 and len(seen) == 2  # batches of 16
    assert seen[0]["input"][0] == "search_document: doc 0"
    emb.embed_query("vpn")
    assert seen[-1]["input"] == ["search_query: vpn"]
