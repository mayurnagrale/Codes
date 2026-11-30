"""CLI: build the vector index from data/docs (and optionally data/poisoned).

    python -m app.ingest                 # add/refresh documents
    python -m app.ingest --reset         # wipe the index first
    python -m app.ingest --reset --with-poisoned   # include the indirect-injection document
"""

from __future__ import annotations

import argparse
import json

from .config import settings
from .embeddings import build_embedder
from .rag import VectorStore, ingest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the existing index first")
    parser.add_argument("--with-poisoned", action="store_true", help="also ingest data/poisoned/*.md")
    args = parser.parse_args()

    model = f" ({settings.embedding_model})" if settings.embedding_provider == "ollama" else ""
    print(f"Embeddings: {settings.embedding_provider}{model} -> {settings.chroma_dir}")
    store = VectorStore(build_embedder())
    summary = ingest(store, include_poisoned=args.with_poisoned, reset=args.reset)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
