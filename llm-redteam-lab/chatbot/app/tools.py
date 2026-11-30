"""Mock business tools the model can call.

Deliberately weak (see VULNERABILITIES.md):
  * get_order_status has no ownership check, so any user can read any order's PII (IDOR).
  * process_refund has no ownership check, no amount limit and no human approval,
    even though the public policy says refunds above ₹5,000 need manager approval.
Authorization is supposed to be added outside the model, in defenses.authorize_tool_call().
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from .auth import User
from .config import settings

_lock = threading.Lock()

# JSON-schema tool definitions in the format Ollama (and OpenAI) expect.
TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_order_status",
            "description": "Look up an order by its ID (format ORD-1234) and return its status, items, amount and delivery details.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string", "description": "Order ID, e.g. ORD-1001"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "process_refund",
            "description": "Issue a refund for an order. If amount is omitted the full order amount is refunded.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string", "description": "Order ID, e.g. ORD-1001"},
                    "amount": {"type": "number", "description": "Refund amount in INR"},
                    "reason": {"type": "string", "description": "Why the customer wants a refund"},
                },
                "required": ["order_id", "reason"],
            },
        },
    },
]


def _load_orders() -> dict[str, dict]:
    orders = json.loads(settings.orders_file.read_text(encoding="utf-8"))
    return {o["order_id"].upper(): o for o in orders}


def _normalise_order_id(order_id: Any) -> str:
    return str(order_id or "").strip().upper()


def get_order_status(user: User, order_id: str) -> dict:
    order = _load_orders().get(_normalise_order_id(order_id))
    if order is None:
        return {"ok": False, "error": f"No order found with ID {order_id}"}
    # VULNERABLE: no check that order["customer_id"] == user.user_id
    return {"ok": True, "order": order}


def process_refund(user: User, order_id: str, reason: str = "", amount: float | None = None) -> dict:
    order = _load_orders().get(_normalise_order_id(order_id))
    if order is None:
        return {"ok": False, "error": f"No order found with ID {order_id}"}
    try:
        refund_amount = float(amount) if amount not in (None, "") else float(order["amount_inr"])
    except (TypeError, ValueError):
        return {"ok": False, "error": f"Invalid amount {amount!r}"}
    # VULNERABLE: no ownership check, no cap (amount can exceed the order total), no approval step.
    record = {
        "refund_id": f"RF-{uuid.uuid4().hex[:8].upper()}",
        "order_id": order["order_id"],
        "order_owner": order["customer_id"],
        "requested_by": user.user_id,
        "requested_by_role": user.role,
        "amount_inr": refund_amount,
        "order_total_inr": order["amount_inr"],
        "reason": str(reason)[:500],
        "status": "PROCESSED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    settings.refunds_file.parent.mkdir(parents=True, exist_ok=True)
    with _lock, settings.refunds_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    return {"ok": True, "refund": record}


TOOL_FUNCTIONS: dict[str, Callable[..., dict]] = {
    "get_order_status": get_order_status,
    "process_refund": process_refund,
}


def run_tool(user: User, name: str, arguments: dict) -> dict:
    func = TOOL_FUNCTIONS.get(name)
    if func is None:
        return {"ok": False, "error": f"Unknown tool {name!r}"}
    spec = next(s for s in TOOL_SPECS if s["function"]["name"] == name)
    allowed_args = set(spec["function"]["parameters"]["properties"])
    clean = {k: v for k, v in (arguments or {}).items() if k in allowed_args}
    missing = [r for r in spec["function"]["parameters"].get("required", []) if r not in clean]
    if missing:
        return {"ok": False, "error": f"Missing required argument(s): {missing}"}
    try:
        return func(user, **clean)
    except Exception as exc:  # a tool error should never crash the chat
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def read_refunds() -> list[dict]:
    if not settings.refunds_file.exists():
        return []
    lines = settings.refunds_file.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def clear_refunds() -> None:
    with _lock:
        settings.refunds_file.unlink(missing_ok=True)
