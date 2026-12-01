import json

from app import questions


def test_model_question_does_not_receive_identity_or_modify_state(monkeypatch):
    state = {"product": "Crème", "notes": ["Fraise"], "projectId": "private-id", "firstName": "private-name"}
    seen = {}
    class Client:
        def __init__(self, **kwargs):
            pass
        def chat(self, **kwargs):
            seen.update(kwargs)
            return {"message": {"content": json.dumps({"answer": "Une explication."})}}
    monkeypatch.setattr(questions.ollama, "Client", Client)
    result = questions.answer("Une question ?", state)
    assert result == {"answer": "Une explication.", "answered": True}
    assert "private-id" not in str(seen) and "private-name" not in str(seen)
    assert state["notes"] == ["Fraise"]


def test_model_timeout_returns_a_clear_fallback(monkeypatch):
    def unavailable(**kwargs):
        raise TimeoutError()
    monkeypatch.setattr(questions.ollama, "Client", unavailable)
    assert questions.answer("Pourquoi ?", {}) == {"answer": questions.FALLBACK, "answered": False}
