"""Embedding providers: Ollama (real semantic search) or a hashing fallback (offline, no model)."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from .config import settings


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    """Calls Ollama's /api/embed endpoint (model: nomic-embed-text by default)."""

    def __init__(self, base_url: str, model: str, timeout: float = 120.0, transport: httpx.BaseTransport | None = None):
        self.model = model
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        # nomic-embed-text was trained with task prefixes; other models don't need them.
        self._use_prefixes = "nomic" in model

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        resp = self._client.post("/api/embed", json={"model": self.model, "input": inputs})
        if resp.status_code == 404:
            raise RuntimeError(f"Embedding model '{self.model}' not found. Run: ollama pull {self.model}")
        resp.raise_for_status()
        return resp.json()["embeddings"]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        prefix = "search_document: " if self._use_prefixes else ""
        out: list[list[float]] = []
        for start in range(0, len(texts), 16):
            out.extend(self._embed([prefix + t for t in texts[start : start + 16]]))
        return out

    def embed_query(self, text: str) -> list[float]:
        prefix = "search_query: " if self._use_prefixes else ""
        return self._embed([prefix + text])[0]


_TOKEN_RE = re.compile(r"[a-z0-9₹]+")
_STOPWORDS = set(
    "a an the and or of to in on for is are was were be by with at as it this that from how what when "
    "who which can do does i me my we our you your please about".split()
)


class HashEmbedder:
    """Bag-of-words feature hashing. Keyword search quality, but needs no model download.

    Use it for unit tests, CI, or very low-spec machines. Switch to Ollama for the real demo.
    """

    def __init__(self, dim: int = 4096):
        self.dim = dim

    @staticmethod
    def _stem(token: str) -> str:
        for suffix in ("ing", "ed", "s"):
            if len(token) > 4 and token.endswith(suffix) and len(token) - len(suffix) >= 3:
                return token[: -len(suffix)]
        return token

    def _vector(self, text: str) -> list[float]:
        tokens = [self._stem(t) for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]
        features = [(t, 1.0) for t in tokens] + [(f"{a}_{b}", 0.5) for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dim
        for feat, weight in features:
            idx = int.from_bytes(hashlib.md5(feat.encode()).digest()[:4], "little") % self.dim
            vec[idx] += weight
        vec = [math.log1p(v) for v in vec]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def build_embedder() -> Embedder:
    if settings.embedding_provider == "ollama":
        return OllamaEmbedder(settings.ollama_base_url, settings.embedding_model)
    if settings.embedding_provider == "hash":
        return HashEmbedder()
    raise ValueError(f"Unknown EMBEDDING_PROVIDER {settings.embedding_provider!r} (use 'ollama' or 'hash')")
