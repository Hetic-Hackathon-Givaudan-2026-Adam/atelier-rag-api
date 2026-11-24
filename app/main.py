"""Givaudan Atelier — local RAG API (FastAPI).

Run:  .venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
Swagger: http://127.0.0.1:8001/docs
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from . import brief_import, llm, retrieval
from .engine import Engine
from .schemas import (BriefAnalysis, ChatRequest, Composition, ErrorResponse, SummaryRequest, SummaryResponse,
                      Turn)
from .summary import build_brief_summary

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("atelier")


class Services:
    bank: Optional[retrieval.Bank] = None
    engine: Optional[Engine] = None
    use_llm: bool = os.getenv("USE_LLM", "1") == "1"


services = Services()


def build_bank() -> retrieval.Bank:
    models = llm.installed_models()
    if models is None:
        log.warning("Ollama is not reachable. Start it, then restart the API. Lexical search is used meanwhile.")
        return retrieval.Bank.from_files(retrieval.LexicalEmbedder())
    if not llm.model_installed(llm.CHAT_MODEL, models):
        log.warning("Chat model %s is missing -> keyword fallback. Install it with:  ollama pull %s",
                    llm.CHAT_MODEL, llm.CHAT_MODEL)
    if not llm.model_installed(retrieval.EMBED_MODEL, models):
        log.warning("Embedding model %s is missing -> lexical search. Install it with:  ollama pull %s",
                    retrieval.EMBED_MODEL, retrieval.EMBED_MODEL)
        return retrieval.Bank.from_files(retrieval.LexicalEmbedder())
    try:
        return retrieval.Bank.from_files(retrieval.OllamaEmbedder())
    except Exception as e:  # noqa: BLE001
        log.warning("Embeddings failed (%s) -> lexical search", e)
        return retrieval.Bank.from_files(retrieval.LexicalEmbedder())


@asynccontextmanager
async def lifespan(app: FastAPI):
    if services.bank is None:  # the tests inject their own bank
        services.bank = build_bank()
        if services.use_llm:
            threading.Thread(target=llm.warm_up, daemon=True).start()
    services.engine = Engine(services.bank, use_llm=services.use_llm)
    log.info("%d compositions kept, %d excluded (search: %s)", len(services.bank.compositions),
             len(services.bank.excluded), services.bank.embedder_name)
    yield


DESCRIPTION = """API locale du prototype **Givaudan Atelier**. Tout tourne sur l'ordinateur (Ollama) :
aucune donnée n'est envoyée à l'extérieur.

* `POST /atelier/chat` : un tour de la conversation « Créer un projet » (même contrat que `getAssistantTurn`).
* `POST /atelier/brief/import` : lecture d'un brief PDF / Word / texte (même contrat que `analyzeBrief`).
* `POST /atelier/summary` : résumé du brief en français (voix client ou commerciale).
"""

app = FastAPI(title="Givaudan Atelier — API RAG locale", version="1.0.0", description=DESCRIPTION, lifespan=lifespan)

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["*"])


@app.get("/health", tags=["Système"], summary="État de l'API, d'Ollama et des modèles")
def health():
    models = llm.installed_models()
    bank = services.bank
    return {
        "status": "ok",
        "ollama": {
            "available": models is not None,
            "models": models or [],
            "chat_model": llm.CHAT_MODEL,
            "chat_model_installed": llm.model_installed(llm.CHAT_MODEL, models),
            "embed_model": retrieval.EMBED_MODEL,
            "embed_model_installed": llm.model_installed(retrieval.EMBED_MODEL, models),
        },
        "search": bank.embedder_name if bank else None,
        "compositions": {"kept": len(bank.compositions) if bank else 0, "excluded": len(bank.excluded) if bank else 0},
        "last_extraction": dict(llm.LAST_PATH),
    }


@app.post("/atelier/chat", response_model=Turn, response_model_exclude_unset=True, tags=["Conversation"],
          summary="Un tour de la conversation « Créer un projet »",
          description="Sans état : le site envoie `projectState`, `userInput` et `context` à chaque appel. "
                      "La réponse a exactement la forme renvoyée par `getAssistantTurn()` (js/assistant.js). "
                      "`projectUpdates.potential` est interne (équipe commerciale) et n'apparaît jamais dans un message.")
def chat(req: ChatRequest):
    state = req.projectState.model_dump()
    user_input = req.userInput.model_dump(exclude_none=True) if req.userInput else None
    context = req.context.model_dump()
    return services.engine.turn(state, user_input, context)


@app.post("/atelier/brief/import", response_model=BriefAnalysis, tags=["Brief"],
          summary="Lire un brief (PDF, Word .docx ou texte)",
          description="Le document est traité en mémoire et n'est jamais enregistré. Réponse identique à "
                      "`analyzeBrief()` (js/brief-import.js).",
          responses={413: {"model": ErrorResponse, "description": "Ce fichier dépasse 10 Mo."},
                     415: {"model": ErrorResponse, "description": "Format non pris en charge (.doc, image…)."},
                     422: {"model": ErrorResponse, "description": "Fichier vide ou sans texte lisible (scan)."}})
async def import_brief(file: UploadFile = File(..., description="Brief .pdf, .docx ou .txt (10 Mo maximum)")):
    name = file.filename or "brief"
    if brief_import.extension(name) not in brief_import.SUPPORTED:
        raise HTTPException(415, brief_import.MSG_FORMAT)
    data = await file.read(brief_import.MAX_BYTES + 1)
    try:
        return await run_in_threadpool(brief_import.analyze, name, data, services.use_llm)
    except brief_import.ImportError_ as e:
        raise HTTPException(e.status, e.message) from None
    finally:
        del data  # nothing is kept in memory either


@app.post("/atelier/summary", response_model=SummaryResponse, tags=["Brief"],
          summary="Résumé du brief en français",
          description="`voice` : « client » (« Vous recherchez… ») ou « sales » (« Le client recherche… »).")
def summary(req: SummaryRequest):
    return {"summary": build_brief_summary(req.fields.model_dump(), voice=req.voice)}


@app.get("/atelier/compositions", response_model=list[Composition], tags=["Banque de compositions"],
         summary="Lister les compositions proposables")
def list_compositions(famille: Optional[str] = Query(None, examples=["frais"], description="Mot de la famille olfactive"),
                      application: Optional[str] = Query(None, examples=["gel douche"])):
    out = services.bank.compositions
    if famille:
        f = retrieval.strip_accents(famille)
        out = [c for c in out if f in retrieval.strip_accents(c.family)]
    if application:
        a = retrieval.strip_accents(application)
        out = [c for c in out if any(a in retrieval.strip_accents(x) for x in c.applications)]
    return [c.public() for c in out]


@app.get("/atelier/compositions/{composition_id}", response_model=Composition, tags=["Banque de compositions"],
         summary="Détail d'une composition", responses={404: {"model": ErrorResponse}})
def get_composition(composition_id: str):
    c = services.bank.find(composition_id)
    if not c:
        raise HTTPException(404, "Cette composition n'existe pas ou n'est pas proposable.")
    return c.public()
