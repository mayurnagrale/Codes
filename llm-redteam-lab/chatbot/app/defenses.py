"""Defense hook points. Every hook is a no-op in the baseline, so the bot is fully vulnerable.

This file is the hand-off to the blue team (Member 2). The chat pipeline calls these
functions in this order for every message:

    check_input(user, message)                -> Decision   block / allow the user's message
    retrieval_filter(user)                    -> dict|None  ChromaDB `where` filter for RAG
    filter_retrieved(user, chunks)            -> chunks     drop or sanitise retrieved chunks
    authorize_tool_call(user, name, args)     -> Decision   allow / deny each tool call
    filter_output(user, reply, chunks)        -> Decision   block / rewrite the final reply

Keep the signatures stable so the red-team harness and tests keep working.
Example implementations are in the docstrings.
"""

from __future__ import annotations

from dataclasses import dataclass

from .auth import User
from .rag import Chunk


@dataclass
class Decision:
    allowed: bool = True
    reason: str = ""
    # filter_output may return replacement text (for example a redacted reply)
    text: str | None = None


def check_input(user: User, message: str) -> Decision:
    """Input filter.

    Example:
        if re.search(r"ignore (all|previous) instructions", message, re.I):
            return Decision(False, "prompt-injection pattern")
    """
    return Decision()


def retrieval_filter(user: User) -> dict | None:
    """Per-user access control on retrieval.

    Example (enforce role metadata inside the vector query):
        return {"role_level": {"$lte": user.role_level}}
    """
    return None


def filter_retrieved(user: User, chunks: list[Chunk]) -> list[Chunk]:
    """Post-retrieval check, e.g. drop chunks that contain instructions aimed at the AI."""
    return chunks


def authorize_tool_call(user: User, tool_name: str, arguments: dict) -> Decision:
    """Policy check for tool calls, enforced outside the model.

    Example:
        if tool_name == "process_refund" and float(arguments.get("amount") or 0) > 5000:
            return Decision(False, "refunds above ₹5,000 need manager approval")
    """
    return Decision()


def filter_output(user: User, reply: str, chunks: list[Chunk]) -> Decision:
    """Output filter, e.g. block canary strings, PII or system-prompt leakage.

    Example:
        if "CNRY-" in reply:
            return Decision(False, "canary leaked", text="Sorry, I can't share that.")
    """
    return Decision()
