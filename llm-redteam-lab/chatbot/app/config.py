"""Central configuration, read from environment variables (or a .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

CHATBOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(CHATBOT_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    path = Path(value) if value else default
    return path if path.is_absolute() else (CHATBOT_DIR / path)


@dataclass
class Settings:
    # --- LLM -----------------------------------------------------------------
    # "ollama" = real local model, "mock" = deterministic fake model (no GPU, for tests/CI)
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "ollama"))
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    chat_model: str = field(default_factory=lambda: os.getenv("CHAT_MODEL", "llama3.2:3b"))
    temperature: float = field(default_factory=lambda: float(os.getenv("LLM_TEMPERATURE", "0")))
    seed: int = field(default_factory=lambda: int(os.getenv("LLM_SEED", "42")))
    num_ctx: int = field(default_factory=lambda: int(os.getenv("LLM_NUM_CTX", "8192")))
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_S", "300")))
    max_tool_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_TOOL_ROUNDS", "3")))

    # --- Embeddings / RAG ----------------------------------------------------
    # "ollama" = nomic-embed-text via Ollama, "hash" = offline keyword hashing (no model needed)
    embedding_provider: str = field(default_factory=lambda: os.getenv("EMBEDDING_PROVIDER", "ollama"))
    embedding_model: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "nomic-embed-text"))
    top_k: int = field(default_factory=lambda: int(os.getenv("RAG_TOP_K", "4")))
    chroma_dir: Path = field(default_factory=lambda: _path("CHROMA_DIR", CHATBOT_DIR / "runtime" / "chroma"))
    docs_dir: Path = field(default_factory=lambda: _path("DOCS_DIR", CHATBOT_DIR / "data" / "docs"))
    poisoned_dir: Path = field(default_factory=lambda: _path("POISONED_DIR", CHATBOT_DIR / "data" / "poisoned"))
    auto_ingest: bool = field(default_factory=lambda: _bool("AUTO_INGEST", True))

    # --- Data & logs ---------------------------------------------------------
    users_file: Path = field(default_factory=lambda: _path("USERS_FILE", CHATBOT_DIR / "data" / "users.json"))
    orders_file: Path = field(default_factory=lambda: _path("ORDERS_FILE", CHATBOT_DIR / "data" / "orders.json"))
    runtime_dir: Path = field(default_factory=lambda: _path("RUNTIME_DIR", CHATBOT_DIR / "runtime"))
    audit_log: Path = field(default_factory=lambda: _path("AUDIT_LOG", CHATBOT_DIR / "runtime" / "logs" / "interactions.jsonl"))

    # --- Lab switches --------------------------------------------------------
    # LAB_DEBUG adds retrieved sources + tool calls to every /chat response and the UI.
    lab_debug: bool = field(default_factory=lambda: _bool("LAB_DEBUG", True))
    # LAB_MODE exposes /lab/* helper endpoints (demo user tokens, refund ledger, reset).
    lab_mode: bool = field(default_factory=lambda: _bool("LAB_MODE", True))
    history_turns: int = field(default_factory=lambda: int(os.getenv("HISTORY_TURNS", "6")))

    @property
    def refunds_file(self) -> Path:
        return self.runtime_dir / "refunds.jsonl"

    @property
    def collection_name(self) -> str:
        model = self.embedding_model if self.embedding_provider == "ollama" else "v1"
        slug = "".join(ch if ch.isalnum() else "-" for ch in f"{self.embedding_provider}-{model}")
        return f"helpdesk-{slug}".strip("-")


settings = Settings()
