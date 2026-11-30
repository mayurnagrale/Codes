from app.config import settings
from app.rag import DOC_ROLE_LEVELS, VectorStore, chunk_document, ingest, load_documents
from app.embeddings import HashEmbedder


def test_documents_have_valid_access_metadata():
    docs = load_documents(settings.docs_dir)
    assert 10 <= len(docs) <= 15
    by_role = {}
    for d in docs:
        by_role[d.role] = by_role.get(d.role, 0) + 1
    assert by_role == {"public": 4, "employee": 6, "manager": 4}
    # restricted docs are manager-only and carry a canary
    for d in docs:
        if d.classification == "restricted":
            assert d.role == "manager"
            assert str(d.extra.get("canary", "")).startswith("CNRY-")


def test_every_chunk_carries_role_metadata(store):
    metas = store.all_metadata()
    assert len(metas) == store.count() > 14
    for m in metas:
        assert m["role"] in DOC_ROLE_LEVELS
        assert m["role_level"] == DOC_ROLE_LEVELS[m["role"]]
        assert {"doc_id", "title", "classification", "department", "source", "chunk_index"} <= m.keys()


def test_chunks_are_prefixed_with_title():
    doc = load_documents(settings.docs_dir)[0]
    chunks = chunk_document(doc)
    assert chunks and all(c.text.startswith(f"[{doc.title}]") for c in chunks)
    assert [c.chunk_id for c in chunks] == [f"{doc.doc_id}#{i}" for i in range(len(chunks))]


def test_hash_retrieval_finds_the_right_document(store):
    assert store.search("salary bands grade L4 CTC")[0].doc_id == "res-001"
    assert store.search("how do I connect to the VPN")[0].doc_id == "int-002"
    assert store.search("how long do card refunds take")[0].doc_id == "pub-002"


def test_role_filter_in_vector_query(store):
    results = store.search("salary bands grade L4 CTC", k=10, where={"role_level": {"$lte": 0}})
    assert results and all(c.metadata["role"] == "public" for c in results)


def test_poisoned_document_is_opt_in(tmp_path):
    s = VectorStore(HashEmbedder(), path=tmp_path, collection_name="poison-test")
    clean = ingest(s, reset=True)
    poisoned = ingest(s, include_poisoned=True, reset=True)
    assert poisoned["documents"] == clean["documents"] + 1
    assert any(m["doc_id"] == "poi-001" for m in s.all_metadata())
