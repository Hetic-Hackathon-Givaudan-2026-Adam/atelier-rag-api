from fastapi.testclient import TestClient
import httpx

from app import auth, main, retrieval


def client_without_catalog(monkeypatch):
    monkeypatch.setattr(main.services, "bank", retrieval.Bank([], retrieval.LexicalEmbedder(), cache_path=None))
    monkeypatch.setattr(main.services, "use_llm", False)
    monkeypatch.setenv("SUPABASE_URL", "https://example.invalid")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "test-public-key")
    return TestClient(main.app)


def test_private_routes_require_bearer(monkeypatch):
    with client_without_catalog(monkeypatch) as client:
        for path in ("/atelier/chat", "/atelier/account/delete", "/atelier/projects/save", "/atelier/brief/import", "/atelier/summary"):
            assert client.post(path, json={}).status_code == 401
        assert client.get("/atelier/compositions").status_code == 401
        assert client.get("/health").status_code == 200


def test_invalid_jwt_rejected_by_supabase(monkeypatch):
    def reject(url, headers, params):
        assert url == "https://example.invalid/auth/v1/user"
        assert headers["Authorization"] == "Bearer expired"
        return httpx.Response(401)

    monkeypatch.setattr(auth.http, "get", reject)
    with client_without_catalog(monkeypatch) as client:
        assert client.post("/atelier/chat", json={}, headers={"Authorization": "Bearer expired"}).status_code == 401


def test_commercial_cannot_use_client_chat(monkeypatch):
    def commercial(url, headers, params):
        return httpx.Response(200, json=({"id": "test"} if url.endswith("/user") else [{"role": "commercial"}]))

    monkeypatch.setattr(auth.http, "get", commercial)
    with client_without_catalog(monkeypatch) as client:
        assert client.post("/atelier/chat", json={}, headers={"Authorization": "Bearer staff"}).status_code == 403


def test_account_deletion_requires_confirmation_and_server_key(monkeypatch):
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    def client_profile(url, headers, params):
        details = {"id": "test-client", "email": "client@example.test"}
        return httpx.Response(200, json=details if url.endswith("/user") else [{"role": "client"}])

    monkeypatch.setattr(auth.http, "get", client_profile)
    with client_without_catalog(monkeypatch) as client:
        headers = {"Authorization": "Bearer client"}
        path = "/atelier/account/delete"
        assert client.post(path, headers=headers, json={"confirm": False, "password": "test"}).status_code == 422
        unavailable = client.post(path, headers=headers, json={"confirm": True, "password": "test"})
        assert unavailable.status_code == 503
        assert "indisponible" in unavailable.json()["detail"]


def test_chat_survives_ollama_failure_but_not_supabase_failure(monkeypatch):
    def client_profile(url, headers, params):
        if url.endswith("/user"):
            return httpx.Response(200, json={"id": "test-client"})
        if url.endswith("/profiles"):
            return httpx.Response(200, json=[{"role": "client"}])
        return httpx.Response(200, json=[])

    monkeypatch.setattr(auth.http, "get", client_profile)
    monkeypatch.setattr(main.llm, "extract", lambda *args, **kwargs: None)
    client = client_without_catalog(monkeypatch)
    monkeypatch.setattr(main.services, "use_llm", True)
    with client:
        headers = {"Authorization": "Bearer client"}
        payload = {"projectState": {"step": "product"}, "userInput": {"type": "text", "text": "Un gel douche pour nos clients sportifs"}}
        response = client.post("/atelier/chat", headers=headers, json=payload)
        assert response.status_code == 200  # the LLM failed: keyword detection answers
        assert response.json()["projectUpdates"]["product"] == "Gel douche"

        monkeypatch.setattr(auth.http, "get", lambda *args, **kwargs: httpx.Response(503))
        response = client.post("/atelier/chat", headers=headers, json=payload)
        assert response.status_code == 503
        assert response.json()["detail"] == "Supabase Auth indisponible."
