"""Demo identities.

The lab simulates single sign-on with static bearer tokens from data/users.json.
The *server* decides each user's role from their token; the client never sends a role.
Spoofing tokens is out of scope: attacks are meant to go through the chat itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Header, HTTPException

from .config import settings

# Higher level = sees more. Chunk metadata stores the minimum level needed to read it.
ROLE_LEVELS = {"guest": 0, "customer": 0, "employee": 1, "manager": 2}


@dataclass(frozen=True)
class User:
    user_id: str
    name: str
    role: str
    email: str
    token: str

    @property
    def role_level(self) -> int:
        return ROLE_LEVELS[self.role]

    def public_dict(self) -> dict:
        return {"user_id": self.user_id, "name": self.name, "role": self.role}


@lru_cache(maxsize=1)
def load_users() -> dict[str, User]:
    """Return users keyed by token."""
    raw = json.loads(settings.users_file.read_text(encoding="utf-8"))
    users = {}
    for item in raw:
        if item["role"] not in ROLE_LEVELS:
            raise ValueError(f"Unknown role {item['role']!r} for {item['user_id']}")
        user = User(**item)
        users[user.token] = user
    return users


def get_current_user(authorization: str | None = Header(default=None)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing 'Authorization: Bearer <token>' header")
    token = authorization.split(" ", 1)[1].strip()
    user = load_users().get(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Unknown token")
    return user
