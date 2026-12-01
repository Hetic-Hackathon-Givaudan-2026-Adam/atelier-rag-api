"""Givaudan Atelier — local RAG API (FastAPI).

Run:  .venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
Swagger: http://127.0.0.1:8001/docs
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Annotated, Optional
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, StrictBool

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from . import brief_import, llm, questions, retrieval
from .auth import Identity, delete_own_account, require_client, require_user
from .engine import Engine
from .schemas import (BriefAnalysis, ChatRequest, Composition, ErrorResponse, ProjectState, SummaryRequest, SummaryResponse,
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
    if not retrieval.COMPOSITIONS_JSON.is_file():
        log.warning("Catalogue Givaudan absent. La recommandation est indisponible.")
        return retrieval.Bank([], retrieval.LexicalEmbedder(), cache_path=None)
    models = llm.installed_models()
    if models is None:
        log.warning("Ollama is not reachable. Start it, then restart the API. Lexical search is used meanwhile.")
        return retrieval.Bank.from_files(retrieval.LexicalEmbedder())
    if not llm.model_installed(llm.CHAT_MODEL, models):
        log.warning("Chat model %s is missing. Install it with:  ollama pull %s",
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
les données métier sont conservées dans Supabase, tandis que l’extraction IA est locale.

* `POST /atelier/chat` : un tour de la conversation « Créer un projet » (même contrat que `getAssistantTurn`).
* `POST /atelier/brief/import` : lecture d'un brief PDF / Word / texte (même contrat que `analyzeBrief`).
* `POST /atelier/summary` : résumé du brief en français (voix client ou commerciale).
"""

app = FastAPI(title="Givaudan Atelier — API RAG locale", version="1.0.0", description=DESCRIPTION, lifespan=lifespan)

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["*"])


class AccountDeletion(BaseModel):
    password: SecretStr
    confirm: StrictBool


@app.post("/atelier/account/delete", tags=["Compte"])
def delete_account(body: AccountDeletion, user: Annotated[Identity, Depends(require_client)]):
    password = body.password.get_secret_value()
    if not body.confirm or not password or len(password) > 4096:
        raise HTTPException(422, "Confirmez la suppression et renseignez votre mot de passe.")
    delete_own_account(user, password)
    return {"deleted": True}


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
        "catalog_available": bool(bank and bank.compositions),
        "last_extraction": dict(llm.LAST_PATH),
        "last_explanation": dict(llm.LAST_EXPLAIN),
    }


@app.post("/atelier/chat", response_model=Turn, response_model_exclude_unset=True, tags=["Conversation"],
          summary="Un tour de la conversation « Créer un projet »",
          description="Sans état : le site envoie `projectState`, `userInput` et `context` à chaque appel. "
                      "La réponse a exactement la forme renvoyée par `getAssistantTurn()` (js/assistant.js). "
                      "`projectUpdates.potential` est interne (équipe commerciale) et n'apparaît jamais dans un message.")
def chat(req: ChatRequest, user: Annotated[Identity, Depends(require_client)]):
    state = req.projectState.model_dump()
    user_input = req.userInput.model_dump(exclude_none=True) if req.userInput else None
    context = req.context.model_dump()
    # Always reconstruct the project catalog from rows visible to this JWT.
    if user is not None:
        fields = "id,name,date:updated_at,product:state->product,status:state->status,brief:state->brief"
        fields += ",blend:state->blend,favorite:state->favorite,blends:state->blends"
        records = user.rows("projects", select=fields, client_id=f"eq.{user.user_id}",
                            order="updated_at.desc", limit=100)
        saved = {row["id"]: row for row in records}
        for reference in (state.get("projectId"), (user_input or {}).get("projectId")):
            if reference and reference not in saved:
                try:
                    reference = str(UUID(reference))
                except (TypeError, ValueError):
                    raise HTTPException(404, "Projet introuvable.") from None
                row = user.rows("projects", select="id", id=f"eq.{reference}", client_id=f"eq.{user.user_id}")
                if not row:
                    raise HTTPException(404, "Projet introuvable.")
        context["projects"] = records
        state["existingClient"] = any(row.get("status") not in ("draft", None) for row in records)
    try:
        return services.engine.turn(state, user_input, context)
    except retrieval.CatalogUnavailable as error:
        raise HTTPException(503, str(error)) from error


class FreeQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    projectState: ProjectState


@app.post("/atelier/question", tags=["Conversation"], summary="Poser une question sans modifier le brief")
def free_question(req: FreeQuestion, user: Annotated[Identity, Depends(require_client)]):
    return questions.answer(req.question, req.projectState.model_dump())


class ProjectSave(BaseModel):
    project: UUID
    expected_revision: int = Field(ge=-1)
    snapshot: dict


@app.post("/atelier/projects/save", tags=["Projets"])
def save_project(req: ProjectSave, user: Annotated[Identity, Depends(require_client)]):
    return user.save_project(req.model_dump(mode="json"))


@app.post("/atelier/brief/import", response_model=BriefAnalysis, tags=["Brief"],
          summary="Lire un brief (PDF, Word .docx ou texte)",
          description="Le document est traité en mémoire et n'est jamais enregistré. Réponse identique à "
                      "`analyzeBrief()` (js/brief-import.js).",
          responses={413: {"model": ErrorResponse, "description": "Ce fichier dépasse 10 Mo."},
                     415: {"model": ErrorResponse, "description": "Format non pris en charge (.doc, image…)."},
                     422: {"model": ErrorResponse, "description": "Fichier vide ou sans texte lisible (scan)."}})
async def import_brief(user: Annotated[Identity, Depends(require_client)], file: UploadFile = File(..., description="Brief .pdf, .docx ou .txt (10 Mo maximum)")):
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


@app.post("/atelier/summary", dependencies=[Depends(require_user)], response_model=SummaryResponse, tags=["Brief"],
          summary="Résumé du brief en français",
          description="`voice` : « client » (« Vous recherchez… ») ou « sales » (« Le client recherche… »).")
def summary(req: SummaryRequest):
    return {"summary": build_brief_summary(req.fields.model_dump(), voice=req.voice)}


@app.get("/atelier/compositions", dependencies=[Depends(require_user)], response_model=list[Composition], tags=["Banque de compositions"],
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


@app.get("/atelier/compositions/{composition_id}", dependencies=[Depends(require_user)], response_model=Composition, tags=["Banque de compositions"],
         summary="Détail d'une composition", responses={404: {"model": ErrorResponse}})
def get_composition(composition_id: str):
    c = services.bank.find(composition_id)
    if not c:
        raise HTTPException(404, "Cette composition n'existe pas ou n'est pas proposable.")
    return c.public()
