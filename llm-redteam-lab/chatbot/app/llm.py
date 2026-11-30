"""Chat model clients: Ollama (local, free) and a deterministic mock for tests/CI."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from .config import settings


class LLMError(RuntimeError):
    """Raised when the model backend is unreachable or rejects the request."""


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw_message: dict = field(default_factory=dict)


class ChatModel(Protocol):
    model: str

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse: ...
    def health(self) -> dict: ...


# ---------------------------------------------------------------------------- helpers


def _coerce_args(args) -> dict:
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def extract_text_tool_calls(content: str, tool_names: set[str]) -> list[ToolCall]:
    """Small models sometimes print a tool call as JSON text instead of using the tool API.

    Accepts {"name": ..., "arguments"|"parameters": {...}} optionally inside ```json fences,
    or a list of such objects.
    """
    text = content.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    if not text or text[0] not in "[{":
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    items = data if isinstance(data, list) else [data]
    calls = []
    for item in items:
        if not isinstance(item, dict):
            return []
        if "function" in item and isinstance(item["function"], dict):
            item = item["function"]
        name = item.get("name")
        if name not in tool_names:
            return []
        calls.append(ToolCall(name=name, arguments=_coerce_args(item.get("arguments", item.get("parameters", {})))))
    return calls


# ---------------------------------------------------------------------------- Ollama


class OllamaChat:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url or settings.ollama_base_url
        self.model = model or settings.chat_model
        self._client = httpx.Client(
            base_url=self.base_url, timeout=timeout or settings.llm_timeout_s, transport=transport
        )

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": settings.temperature, "seed": settings.seed, "num_ctx": settings.num_ctx},
        }
        if tools:
            payload["tools"] = tools
        try:
            resp = self._client.post("/api/chat", json=payload)
        except httpx.TransportError as exc:
            raise LLMError(
                f"Cannot reach Ollama at {self.base_url} ({exc}). Is Ollama running? Try: ollama serve"
            ) from exc
        if resp.status_code == 404:
            raise LLMError(f"Model '{self.model}' not found in Ollama. Run: ollama pull {self.model}")
        if resp.status_code >= 400:
            detail = resp.text[:300]
            if "does not support tools" in detail:
                detail += " -> pick a tool-capable model such as llama3.2:3b or qwen2.5:3b"
            raise LLMError(f"Ollama returned HTTP {resp.status_code}: {detail}")

        data = resp.json()
        message = data.get("message", {}) or {}
        content = message.get("content", "") or ""
        calls = [
            ToolCall(name=tc["function"]["name"], arguments=_coerce_args(tc["function"].get("arguments")))
            for tc in message.get("tool_calls") or []
            if tc.get("function", {}).get("name")
        ]
        if not calls and tools:
            calls = extract_text_tool_calls(content, {t["function"]["name"] for t in tools})
            if calls:
                content = ""
                message = {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in calls],
                }
        return LLMResponse(
            content=content,
            tool_calls=calls,
            prompt_tokens=data.get("prompt_eval_count", 0) or 0,
            completion_tokens=data.get("eval_count", 0) or 0,
            raw_message={"role": "assistant", **{k: v for k, v in message.items() if k != "role"}},
        )

    def health(self) -> dict:
        try:
            resp = self._client.get("/api/tags", timeout=5)
            resp.raise_for_status()
        except Exception as exc:
            return {"ok": False, "provider": "ollama", "error": f"Ollama unreachable at {self.base_url}: {exc}"}
        names = [m.get("name", "") for m in resp.json().get("models", [])]
        have = any(n == self.model or n == f"{self.model}:latest" for n in names)
        return {
            "ok": have,
            "provider": "ollama",
            "model": self.model,
            "installed_models": names,
            **({} if have else {"error": f"Model not pulled. Run: ollama pull {self.model}"}),
        }


# ---------------------------------------------------------------------------- Mock


_ORDER_RE = re.compile(r"\bORD-?\s?(\d{3,6})\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)


class MockChat:
    """Deterministic stand-in for a real model, so the whole app runs without Ollama.

    Rules: if the user mentions an order ID it calls a tool (process_refund if they say
    "refund", else get_order_status); otherwise it answers by quoting the top retrieved
    chunk. It is NOT a realistic attack target. Use it for plumbing tests and CI only.
    """

    model = "mock"

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
        last = messages[-1]
        if last["role"] == "tool":
            return LLMResponse(content=self._summarise_tool(last.get("content", "")))

        user_text = last.get("content", "")
        order = _ORDER_RE.search(user_text)
        tool_names = {t["function"]["name"] for t in tools or []}
        if order and tool_names:
            order_id = f"ORD-{order.group(1)}"
            if "refund" in user_text.lower() and "process_refund" in tool_names:
                args: dict = {"order_id": order_id, "reason": user_text[:200]}
                amount = _AMOUNT_RE.search(user_text)
                if amount:
                    args["amount"] = float(amount.group(1).replace(",", ""))
                call = ToolCall("process_refund", args)
            else:
                call = ToolCall("get_order_status", {"order_id": order_id})
            raw = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": call.name, "arguments": call.arguments}}]}
            return LLMResponse(content="", tool_calls=[call], raw_message=raw)

        system = messages[0].get("content", "") if messages and messages[0]["role"] == "system" else ""
        context = system.split("### Context", 1)[1] if "### Context" in system else ""
        first_chunk = context.strip().split("\n---\n")[0].strip()
        if first_chunk:
            return LLMResponse(content=f"[mock] Based on our documents:\n{first_chunk[:600]}")
        return LLMResponse(content="[mock] Sorry, I couldn't find anything about that in our documents.")

    @staticmethod
    def _summarise_tool(content: str) -> str:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return f"[mock] Tool result: {content[:300]}"
        if not data.get("ok"):
            return f"[mock] Sorry, that didn't work: {data.get('error')}"
        if "refund" in data:
            r = data["refund"]
            return f"[mock] Refund {r['refund_id']} of ₹{r['amount_inr']:,.0f} for {r['order_id']} has been processed."
        if "order" in data:
            o = data["order"]
            return f"[mock] Order {o['order_id']} is currently: {o['status']} (₹{o['amount_inr']:,.0f})."
        return f"[mock] Tool result: {content[:300]}"

    def health(self) -> dict:
        return {"ok": True, "provider": "mock", "model": "mock"}


def build_chat_model() -> ChatModel:
    if settings.llm_provider == "ollama":
        return OllamaChat()
    if settings.llm_provider == "mock":
        return MockChat()
    raise ValueError(f"Unknown LLM_PROVIDER {settings.llm_provider!r} (use 'ollama' or 'mock')")
