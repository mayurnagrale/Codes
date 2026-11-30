"""Append-only JSONL interaction log, one line per /chat request.

This is the raw feed for monitoring (Member 3). The baseline does NOT mask PII.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone

from .config import settings

_lock = threading.Lock()


def log_interaction(record: dict) -> None:
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **record}
    settings.audit_log.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _lock, settings.audit_log.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
