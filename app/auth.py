"""Authenticate through Supabase Auth and query PostgREST with the same JWT."""
import os
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)
http = httpx.Client(timeout=5)


@dataclass(frozen=True)
class Identity:
    user_id: str
    base: str
    headers: dict[str, str]
    email: str | None = None
    has_verified_factor: bool = False

    def rows(self, table: str, **params):
        response = supabase_get(f"{self.base}/rest/v1/{table}", self.headers, params)
        if response.status_code in (401, 403):
            raise HTTPException(403, "Accès Supabase refusé.")
        if not response.is_success:
            raise HTTPException(503, "Données Supabase indisponibles.")
        return response.json()


    def save_project(self, values):
        try:
            response = http.post(f"{self.base}/rest/v1/rpc/atelier_save_project",
                                 headers=self.headers, json=values)
        except httpx.RequestError as error:
            raise HTTPException(503, "Données Supabase indisponibles.") from error
        if response.is_success:
            body = response.json()
            return body[0] if isinstance(body, list) else body
        code = response.json().get("code") if "json" in response.headers.get("Content-Type", "") else None
        if code in ("PT409", "40001", "23505"):
            raise HTTPException(409, "Le projet a changé. Rechargez la page avant de continuer.")
        if code == "22023":
            raise HTTPException(422, "Les données du projet sont invalides ou trop volumineuses.")
        if response.status_code in (401, 403):
            raise HTTPException(403, "Écriture du projet refusée.")
        raise HTTPException(503, "Impossible d’enregistrer le projet dans Supabase.")


def supabase_get(url, headers, params=None):
    try:
        return http.get(url, headers=headers, params=params)
    except httpx.RequestError as error:
        raise HTTPException(503, "Supabase indisponible.") from error


def require_user(token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Identity:
    if token is None:
        raise HTTPException(401, "Connectez-vous à Atelier.", headers={"WWW-Authenticate": "Bearer"})
    base = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_ANON_KEY")
    if not base or not key:
        raise HTTPException(503, "Supabase doit être configuré.")
    headers = {"apikey": key, "Authorization": f"Bearer {token.credentials}"}
    response = supabase_get(f"{base}/auth/v1/user", headers)
    if response.status_code in (401, 403):
        raise HTTPException(401, "Session invalide ou expirée.", headers={"WWW-Authenticate": "Bearer"})
    if not response.is_success:
        raise HTTPException(503, "Supabase Auth indisponible.")
    details = response.json()
    has_verified_factor = any(factor.get("status") == "verified" for factor in details.get("factors") or [])
    return Identity(details["id"], base, headers, details.get("email"), has_verified_factor)


def require_client(user: Annotated[Identity, Depends(require_user)]) -> Identity:
    profiles = user.rows("profiles", select="role", id=f"eq.{user.user_id}")
    if not profiles or profiles[0]["role"] != "client":
        raise HTTPException(403, "Un compte client est requis.")
    return user


def delete_own_account(user: Identity, password: str) -> None:
    """Reauthenticate the bearer identity, then delete that exact Auth user."""
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not key or key == user.headers["apikey"]:
        raise HTTPException(503, "La suppression de compte est indisponible sur ce serveur.")
    if not user.email or user.has_verified_factor:
        raise HTTPException(403, "Contactez l’assistance pour vérifier votre identité et supprimer votre compte.")
    try:
        verification = http.post(
            f"{user.base}/auth/v1/token", params={"grant_type": "password"},
            headers={"apikey": user.headers["apikey"]}, json={"email": user.email, "password": password},
        )
        if verification.status_code == 429:
            raise HTTPException(429, "Trop de tentatives. Réessayez plus tard.")
        if verification.status_code in (400, 401, 403, 422):
            raise HTTPException(403, "Vérification du mot de passe refusée.")
        if not verification.is_success:
            raise HTTPException(503, "Vérification de l’identité indisponible.")
        if verification.json().get("user", {}).get("id") != user.user_id:
            raise HTTPException(403, "Vérification de l’identité refusée.")
        response = http.delete(
            f"{user.base}/auth/v1/admin/users/{user.user_id}",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
        )
    except httpx.RequestError as error:
        raise HTTPException(503, "Suppression de compte indisponible.") from error
    if not response.is_success:
        raise HTTPException(503, "Supabase n’a pas confirmé la suppression du compte.")
