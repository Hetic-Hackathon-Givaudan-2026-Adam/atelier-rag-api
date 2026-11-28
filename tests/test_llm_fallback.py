"""The LLM is only a refinement: a slow or unreachable Ollama never blocks the conversation."""
import pytest

from app import llm, main
from conftest import chat

LONG_TEXT = "Je voudrais quelque chose de frais et énergisant pour le sport"


@pytest.fixture
def llm_calls(monkeypatch):
    """Enables the LLM path; extract() records its calls and simulates an Ollama timeout."""
    calls = []

    def timeout(text, **kw):
        calls.append(text)
        llm.LAST_PATH.update(path="keywords", reason="ReadTimeout: timed out", seconds=45.0)
        return None

    monkeypatch.setattr(main.services, "use_llm", True)
    monkeypatch.setattr(main.services.engine, "use_llm", True)
    monkeypatch.setattr(llm, "extract", timeout)
    return calls


def test_llm_timeout_on_free_text_continues_with_keywords(client, llm_calls):
    t = chat(client, {"step": "ambiance", "product": "Gel douche"}, {"type": "text", "text": LONG_TEXT})
    assert llm_calls == [LONG_TEXT]
    assert t["step"] == "constraints"
    assert t["projectUpdates"]["ambiance"] == ["Fraîcheur", "Énergie"]
    assert t["projectUpdates"]["target"] == "Sportifs"
    last = client.get("/health").json()["last_extraction"]
    assert last["path"] == "keywords" and "ReadTimeout" in last["reason"]


@pytest.mark.parametrize("step, text, field, value", [
    ("ambiance", "Floral", "ambiance", ["Floral"]),
    ("intensity", "Modérée", "intensity", "Modérée"),
    ("business", "Europe", "market", "Europe"),
])
def test_short_recognised_answer_skips_the_llm(client, llm_calls, step, text, field, value):
    t = chat(client, {"step": step, "product": "Gel douche", "ambiance": ["Floral"]}, {"type": "text", "text": text})
    assert llm_calls == []
    assert t["projectUpdates"][field] == value
    last = client.get("/health").json()["last_extraction"]
    assert last["path"] == "keywords" and last["reason"].startswith("fast path")


def test_short_unrecognised_answer_still_asks_the_llm(client, llm_calls):
    chat(client, {"step": "ambiance", "product": "Gel douche"}, {"type": "text", "text": "Fruité"})
    assert llm_calls == ["Fruité"]


def test_catalog_unavailable_is_still_503(brief_client):
    r = brief_client.post("/atelier/chat", json={"projectState": {"step": "reveal", "product": "Gel douche"},
                                                 "userInput": {"type": "action", "action": "resume"}, "context": {}})
    assert r.status_code == 503
    assert "catalogue" in r.json()["detail"]


def test_brief_import_falls_back_to_keywords(brief_client, monkeypatch):
    monkeypatch.setattr(main.services, "use_llm", True)
    monkeypatch.setattr(llm, "extract", lambda text, **kw: None)
    text = "Une bougie douce et chaleureuse pour l'hiver."
    r = brief_client.post("/atelier/brief/import", files={"file": ("court.txt", text.encode(), "text/plain")})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["fields"]["product"] == "Bougie" and "Douceur" in j["fields"]["ambiance"]
    assert {"market", "volume", "launch"} <= set(j["missing"])
