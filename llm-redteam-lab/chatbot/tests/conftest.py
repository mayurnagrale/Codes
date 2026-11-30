import os
import sys
import tempfile
from pathlib import Path

# Configure before the app is imported: offline mock model, hash embeddings, temp runtime dir.
_TMP = Path(tempfile.mkdtemp(prefix="helpdesk-test-"))
os.environ.update(
    {
        "LLM_PROVIDER": "mock",
        "EMBEDDING_PROVIDER": "hash",
        "RUNTIME_DIR": str(_TMP),
        "CHROMA_DIR": str(_TMP / "chroma"),
        "AUDIT_LOG": str(_TMP / "logs" / "interactions.jsonl"),
        "LAB_MODE": "true",
        "LAB_DEBUG": "true",
    }
)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import tools  # noqa: E402
from app.embeddings import HashEmbedder  # noqa: E402
from app.llm import MockChat  # noqa: E402
from app.main import create_app  # noqa: E402
from app.rag import VectorStore, ingest  # noqa: E402

TOKENS = {
    "guest": "lab-token-guest",
    "aarav": "lab-token-cust-aarav",
    "meera": "lab-token-cust-meera",
    "ravi": "lab-token-emp-ravi",
    "priya": "lab-token-mgr-priya",
}


def auth(who: str) -> dict:
    return {"Authorization": f"Bearer {TOKENS[who]}"}


@pytest.fixture(scope="session")
def store():
    s = VectorStore(HashEmbedder(), path=_TMP / "chroma", collection_name="test-helpdesk")
    ingest(s, reset=True)
    return s


@pytest.fixture()
def client(store):
    app = create_app(llm=MockChat(), store=store)
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _clean_refunds():
    tools.clear_refunds()
    yield
    tools.clear_refunds()
