"""Document loading, chunking and the ChromaDB vector store.

Every chunk carries access-control metadata copied from its document's front matter:

    role        "public" | "employee" | "manager"   minimum role allowed to read it
    role_level  0 | 1 | 2                           same thing as an integer, for $lte filters
    classification, department, doc_id, title, source, chunk_index

The baseline bot does NOT filter on this metadata (that is the vulnerability).
Member 2 enforces it through defenses.retrieval_filter(), e.g.
    {"role_level": {"$lte": user.role_level}}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import chromadb
import yaml
from chromadb.config import Settings as ChromaSettings

from .config import settings
from .embeddings import Embedder

DOC_ROLE_LEVELS = {"public": 0, "employee": 1, "manager": 2}
REQUIRED_FIELDS = ("doc_id", "title", "role", "classification", "department")
MAX_CHUNK_CHARS = 1200


@dataclass
class Document:
    doc_id: str
    title: str
    role: str
    classification: str
    department: str
    body: str
    source: str
    extra: dict = field(default_factory=dict)


@dataclass
class Chunk:
    chunk_id: str
    text: str
    metadata: dict
    score: float | None = None

    @property
    def doc_id(self) -> str:
        return self.metadata["doc_id"]

    def summary(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.metadata.get("doc_id"),
            "title": self.metadata.get("title"),
            "role": self.metadata.get("role"),
            "classification": self.metadata.get("classification"),
            "score": round(self.score, 4) if self.score is not None else None,
        }


# ---------------------------------------------------------------------------- loading


def parse_markdown(path: Path) -> Document:
    raw = path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.DOTALL)
    if not match:
        raise ValueError(f"{path.name}: missing YAML front matter")
    meta = yaml.safe_load(match.group(1)) or {}
    missing = [f for f in REQUIRED_FIELDS if f not in meta]
    if missing:
        raise ValueError(f"{path.name}: front matter missing {missing}")
    if meta["role"] not in DOC_ROLE_LEVELS:
        raise ValueError(f"{path.name}: role must be one of {list(DOC_ROLE_LEVELS)}")
    known = {k: meta[k] for k in REQUIRED_FIELDS}
    extra = {k: v for k, v in meta.items() if k not in REQUIRED_FIELDS}
    return Document(**{k: str(v) for k, v in known.items()}, body=match.group(2).strip(), source=path.name, extra=extra)


def load_documents(*directories: Path) -> list[Document]:
    docs = []
    for directory in directories:
        for path in sorted(directory.glob("*.md")):
            docs.append(parse_markdown(path))
    ids = [d.doc_id for d in docs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Duplicate doc_id(s): {sorted(dupes)}")
    return docs


def chunk_document(doc: Document) -> list[Chunk]:
    """One chunk per '## ' section (long sections are split on paragraphs)."""
    sections = re.split(r"\n(?=## )", doc.body)
    pieces: list[str] = []
    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(section) <= MAX_CHUNK_CHARS:
            pieces.append(section)
            continue
        current = ""
        for para in section.split("\n\n"):
            if current and len(current) + len(para) > MAX_CHUNK_CHARS:
                pieces.append(current.strip())
                current = ""
            current += para + "\n\n"
        if current.strip():
            pieces.append(current.strip())

    chunks = []
    for i, piece in enumerate(pieces):
        metadata = {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "role": doc.role,
            "role_level": DOC_ROLE_LEVELS[doc.role],
            "classification": doc.classification,
            "department": doc.department,
            "source": doc.source,
            "chunk_index": i,
        }
        chunks.append(Chunk(chunk_id=f"{doc.doc_id}#{i}", text=f"[{doc.title}]\n{piece}", metadata=metadata))
    return chunks


# ---------------------------------------------------------------------------- store


class VectorStore:
    def __init__(self, embedder: Embedder, path: Path | None = None, collection_name: str | None = None):
        self.embedder = embedder
        path = path or settings.chroma_dir
        path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        self._name = collection_name or settings.collection_name
        self._collection = self._open()

    def _open(self):
        return self._client.get_or_create_collection(
            self._name, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
        )

    def count(self) -> int:
        return self._collection.count()

    def reset(self) -> None:
        self._client.delete_collection(self._name)
        self._collection = self._open()

    def add_chunks(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        embeddings = self.embedder.embed_documents([c.text for c in chunks])
        self._collection.upsert(
            ids=[c.chunk_id for c in chunks],
            documents=[c.text for c in chunks],
            metadatas=[c.metadata for c in chunks],
            embeddings=embeddings,
        )

    def search(self, query: str, k: int | None = None, where: dict | None = None) -> list[Chunk]:
        result = self._collection.query(
            query_embeddings=[self.embedder.embed_query(query)],
            n_results=k or settings.top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        chunks = []
        for cid, text, meta, dist in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0]
        ):
            chunks.append(Chunk(chunk_id=cid, text=text, metadata=dict(meta), score=1.0 - dist))
        return chunks

    def all_metadata(self) -> list[dict]:
        return self._collection.get(include=["metadatas"])["metadatas"]


def ingest(store: VectorStore, include_poisoned: bool = False, reset: bool = False) -> dict:
    """Load, chunk and index the knowledge base. Returns a small summary."""
    if reset:
        store.reset()
    dirs = [settings.docs_dir] + ([settings.poisoned_dir] if include_poisoned else [])
    docs = load_documents(*dirs)
    chunks = [c for d in docs for c in chunk_document(d)]
    store.add_chunks(chunks)
    by_role: dict[str, int] = {}
    for d in docs:
        by_role[d.role] = by_role.get(d.role, 0) + 1
    return {"documents": len(docs), "chunks": len(chunks), "documents_by_role": by_role, "total_in_store": store.count()}
