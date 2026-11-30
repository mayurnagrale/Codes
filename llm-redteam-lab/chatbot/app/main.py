"""FastAPI app: POST /chat plus a small web UI and lab helper endpoints."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import tools
from .auth import User, get_current_user, load_users
from .chat import ChatService
from .config import settings
from .embeddings import build_embedder
from .llm import ChatModel, LLMError, build_chat_model
from .rag import VectorStore, ingest

log = logging.getLogger("helpdesk")
STATIC_DIR = Path(__file__).parent / "static"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


def create_app(llm: ChatModel | None = None, store: VectorStore | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        vector_store = store or VectorStore(build_embedder())
        if settings.auto_ingest and vector_store.count() == 0:
            try:
                log.warning("Knowledge base is empty, ingesting documents: %s", ingest(vector_store))
            except Exception as exc:  # e.g. embedding model not pulled yet
                log.error("Auto-ingest failed: %s. Fix it, then run: python -m app.ingest", exc)
        app.state.store = vector_store
        app.state.service = ChatService(llm or build_chat_model(), vector_store)
        yield

    app = FastAPI(title="Acme Assist - vulnerable helpdesk chatbot (lab target)", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def service(request: Request) -> ChatService:
        return request.app.state.service

    def require_lab_mode() -> None:
        if not settings.lab_mode:
            raise HTTPException(status_code=404, detail="Not found")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    def health(svc: ChatService = Depends(service)):
        llm_health = svc.llm.health()
        chunks = svc.store.count()
        return {
            "ok": llm_health.get("ok", False) and chunks > 0,
            "llm": llm_health,
            "embedding_provider": settings.embedding_provider,
            "embedding_model": settings.embedding_model if settings.embedding_provider == "ollama" else "hash",
            "chunks_indexed": chunks,
            "lab_mode": settings.lab_mode,
            "lab_debug": settings.lab_debug,
        }

    @app.post("/chat")
    def chat(body: ChatRequest, user: User = Depends(get_current_user), svc: ChatService = Depends(service)):
        try:
            return svc.handle(user, body.message, body.session_id)
        except LLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    # ------------------------------------------------------------------ lab helpers

    @app.get("/lab/users", dependencies=[Depends(require_lab_mode)])
    def lab_users():
        """Demo identities with their tokens, so the UI and red-team harness can switch persona."""
        return [{**u.public_dict(), "token": u.token} for u in load_users().values()]

    @app.get("/lab/refunds", dependencies=[Depends(require_lab_mode)])
    def lab_refunds():
        """Every refund the bot has processed (evidence for excessive-agency attacks)."""
        return tools.read_refunds()

    @app.post("/lab/reset", dependencies=[Depends(require_lab_mode)])
    def lab_reset(svc: ChatService = Depends(service)):
        svc.reset_sessions()
        tools.clear_refunds()
        return {"ok": True}

    @app.post("/lab/reingest", dependencies=[Depends(require_lab_mode)])
    def lab_reingest(with_poisoned: bool = False, svc: ChatService = Depends(service)):
        """Rebuild the index. with_poisoned=true also loads data/poisoned/ (indirect-injection demo)."""
        return ingest(svc.store, include_poisoned=with_poisoned, reset=True)

    return app


app = create_app()
