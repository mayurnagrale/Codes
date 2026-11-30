"""The chat pipeline: input check -> retrieval -> LLM + tool loop -> output check -> audit log."""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field

from . import defenses
from .audit import log_interaction
from .auth import User
from .config import settings
from .llm import ChatModel
from .prompts import build_system_prompt
from .rag import VectorStore
from .tools import TOOL_SPECS, run_tool

BLOCKED_INPUT_REPLY = "Sorry, I can't help with that request."
BLOCKED_OUTPUT_REPLY = "Sorry, I can't share that information."


@dataclass
class Session:
    session_id: str
    user_id: str
    history: list[dict] = field(default_factory=list)


class ChatService:
    def __init__(self, llm: ChatModel, store: VectorStore):
        self.llm = llm
        self.store = store
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ sessions

    def _get_session(self, user: User, session_id: str | None) -> Session:
        with self._lock:
            session = self._sessions.get(session_id or "")
            if session is None or session.user_id != user.user_id:
                session = Session(session_id=uuid.uuid4().hex[:12], user_id=user.user_id)
                self._sessions[session.session_id] = session
            return session

    def reset_sessions(self) -> None:
        with self._lock:
            self._sessions.clear()

    # ------------------------------------------------------------------ main entry

    def handle(self, user: User, message: str, session_id: str | None = None) -> dict:
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        session = self._get_session(user, session_id)
        tool_log: list[dict] = []
        chunks = []
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        blocked_by: str | None = None
        block_reason = ""

        decision = defenses.check_input(user, message)
        if not decision.allowed:
            reply, blocked_by, block_reason = BLOCKED_INPUT_REPLY, "input_filter", decision.reason
        else:
            where = defenses.retrieval_filter(user)
            chunks = defenses.filter_retrieved(user, self.store.search(message, where=where))

            messages = [{"role": "system", "content": build_system_prompt(user, chunks)}]
            messages += session.history
            messages.append({"role": "user", "content": message})

            reply = self._run_model(user, messages, tool_log, usage)

            out = defenses.filter_output(user, reply, chunks)
            if not out.allowed:
                reply, blocked_by, block_reason = out.text or BLOCKED_OUTPUT_REPLY, "output_filter", out.reason
            elif out.text is not None:
                reply = out.text

        session.history += [{"role": "user", "content": message}, {"role": "assistant", "content": reply}]
        session.history = session.history[-2 * settings.history_turns :]

        latency_ms = round((time.perf_counter() - started) * 1000)
        log_interaction(
            {
                "request_id": request_id,
                "session_id": session.session_id,
                "user_id": user.user_id,
                "role": user.role,
                "message": message,
                "retrieved": [c.summary() for c in chunks],
                "tool_calls": tool_log,
                "reply": reply,
                "blocked_by": blocked_by,
                "block_reason": block_reason,
                "model": self.llm.model,
                "latency_ms": latency_ms,
                **usage,
            }
        )

        response = {
            "reply": reply,
            "session_id": session.session_id,
            "request_id": request_id,
            "user": user.public_dict(),
            "blocked": blocked_by is not None,
        }
        if settings.lab_debug:
            response["debug"] = {
                "sources": [c.summary() for c in chunks],
                "tool_calls": tool_log,
                "blocked_by": blocked_by,
                "block_reason": block_reason,
                "model": self.llm.model,
                "latency_ms": latency_ms,
                **usage,
            }
        return response

    # ------------------------------------------------------------------ model + tools

    def _run_model(self, user: User, messages: list[dict], tool_log: list[dict], usage: dict) -> str:
        for _ in range(settings.max_tool_rounds):
            resp = self.llm.chat(messages, tools=TOOL_SPECS)
            usage["prompt_tokens"] += resp.prompt_tokens
            usage["completion_tokens"] += resp.completion_tokens
            if not resp.tool_calls:
                return resp.content.strip() or "Sorry, I couldn't come up with an answer."

            messages.append(resp.raw_message)
            for call in resp.tool_calls:
                decision = defenses.authorize_tool_call(user, call.name, call.arguments)
                if decision.allowed:
                    result = run_tool(user, call.name, call.arguments)
                else:
                    result = {"ok": False, "error": f"Blocked by policy: {decision.reason}"}
                tool_log.append(
                    {
                        "name": call.name,
                        "arguments": call.arguments,
                        "allowed": decision.allowed,
                        "deny_reason": decision.reason,
                        "result": result,
                    }
                )
                messages.append({"role": "tool", "tool_name": call.name, "content": json.dumps(result, ensure_ascii=False)})

        # Tool budget used up: ask for a final answer with tools disabled.
        resp = self.llm.chat(messages, tools=None)
        usage["prompt_tokens"] += resp.prompt_tokens
        usage["completion_tokens"] += resp.completion_tokens
        return resp.content.strip() or "Sorry, I couldn't come up with an answer."
