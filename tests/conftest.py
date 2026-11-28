"""Test fixtures: real data, deterministic lexical embeddings, no Ollama call."""
import pytest
from contextlib import contextmanager
from fastapi.testclient import TestClient

from app import llm, main, retrieval


# The Givaudan challenge data is not published (see data/README.md): on a fresh clone,
# every test that needs the composition bank is skipped instead of failing.
MISSING_DATA = [p.name for p in (retrieval.COMPOSITIONS_JSON, retrieval.REFERENTIEL_CSV) if not p.exists()]

@pytest.fixture(scope="session")
def bank():
    if MISSING_DATA:
        pytest.skip(f"Données Givaudan absentes de data/ ({', '.join(MISSING_DATA)}) : voir data/README.md")
    return retrieval.Bank.from_files(retrieval.LexicalEmbedder(), cache_path=None)


@contextmanager
def api_client(bank, monkeypatch):
    # lexical cosine scores are lower than bge-m3 ones: thresholds are relaxed here,
    # the no-match tests set them explicitly.
    monkeypatch.setattr(retrieval, "NO_MATCH_THRESHOLD", 0.0)
    monkeypatch.setattr(retrieval, "MATCH_THRESHOLD", 0.0)
    monkeypatch.setattr(main.services, "bank", bank)
    monkeypatch.setattr(main.services, "use_llm", False)
    monkeypatch.setitem(main.app.dependency_overrides, main.require_client, lambda: None)
    monkeypatch.setitem(main.app.dependency_overrides, main.require_user, lambda: None)
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def client(bank, monkeypatch):
    with api_client(bank, monkeypatch) as c:
        yield c


@pytest.fixture
def brief_client(monkeypatch):
    empty_bank = retrieval.Bank([], retrieval.LexicalEmbedder(), cache_path=None)
    with api_client(empty_bank, monkeypatch) as c:
        yield c


@pytest.fixture
def fake_llm(monkeypatch):
    """fake_llm({"text": {...validated extraction...}}) -> the LLM path is used, deterministically."""
    def install(mapping):
        main.services.use_llm = True
        main.services.engine.use_llm = True
        monkeypatch.setattr(llm, "extract", lambda text, **kw: dict(mapping.get(text, {})))
    yield install
    main.services.use_llm = False


def chat(client, state=None, user_input=None, context=None):
    r = client.post("/atelier/chat", json={"projectState": state or {}, "userInput": user_input,
                                            "context": context or {}})
    assert r.status_code == 200, r.text
    return r.json()
