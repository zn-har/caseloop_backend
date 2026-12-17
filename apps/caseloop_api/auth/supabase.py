"""Supabase manages passwords for linked accounts. Caseloop issues its own sessions."""

import logging
import re
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import HTTPException

from .settings import setting

log = logging.getLogger("caseloop.supabase")


def project_url(*, social: bool = False) -> str:
    name = "CASELOOP_SUPABASE_SOCIAL_URL" if social else "CASELOOP_SUPABASE_URL"
    url = (setting(name) or "").rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9]+\.supabase\.co", url):
        raise HTTPException(503, "The sign-in service is not configured.")
    if social and url == (setting("CASELOOP_SUPABASE_URL") or "").rstrip("/"):
        raise HTTPException(503, "Client social sign-in requires a separate project.")
    return url


def auth_request(method: str, path: str, *, admin: bool = False, social: bool = False, body: dict | None = None):
    url = project_url(social=social)
    key_name = "CASELOOP_SUPABASE_SECRET_KEY" if admin else (
        "CASELOOP_SUPABASE_SOCIAL_PUBLISHABLE_KEY" if social else "CASELOOP_SUPABASE_PUBLISHABLE_KEY"
    )
    key = setting(key_name)
    if not key:
        raise HTTPException(503, "The sign-in service is not configured.")
    headers = {"apikey": key}
    if admin and not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    try:
        return httpx.request(method, f"{url}/auth/v1/{path}", headers=headers, json=body, timeout=8)
    except httpx.RequestError:
        raise HTTPException(503, "The sign-in service is temporarily unavailable.") from None


def create_user(email: str, password: str) -> str:
    # Caseloop confirms the email and gates all workspace access on that confirmation.
    response = auth_request("POST", "admin/users", admin=True, body={
        "email": email, "password": password, "email_confirm": True,
    })
    if not response.is_success:
        raise HTTPException(503, "Could not set up sign-in. Please try again later.")
    return subject(response.json())


def error_code(response) -> str | None:
    try:
        return response.json().get("error_code")
    except (ValueError, AttributeError):
        return None


def delete_user(account_id: str) -> None:
    """Undo create_user when the Caseloop account behind it could not be saved."""
    try:
        response = auth_request("DELETE", f"admin/users/{UUID(account_id)}", admin=True)
        if not response.is_success:
            log.error("Could not delete orphaned Supabase user %s (HTTP %s)", account_id, response.status_code)
    except HTTPException:
        log.error("Could not delete orphaned Supabase user %s", account_id)


def subject(user: dict) -> str:
    try:
        return str(UUID(user["id"]))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(503, "The sign-in service returned an invalid account.") from None


def authenticate(email: str, password: str) -> str | None:
    response = auth_request("POST", "token?grant_type=password", body={
        "email": email, "password": password,
    })
    if response.status_code == 400 and error_code(response) == "invalid_credentials":
        return None
    if response.status_code == 429:
        raise HTTPException(429, "Too many attempts. Try again later.")
    if not response.is_success:
        raise HTTPException(503, "The sign-in service is temporarily unavailable.")
    return subject(response.json().get("user", {}))


def update_password(account_id: str, password: str) -> None:
    response = auth_request("PUT", f"admin/users/{UUID(account_id)}", admin=True, body={"password": password})
    if not response.is_success:
        raise HTTPException(503, "Could not change your password. Please try again later.")


def client_providers() -> list[dict[str, str]]:
    if not setting("CASELOOP_SUPABASE_SOCIAL_PUBLISHABLE_KEY"):
        return []
    try:
        project_url(social=True)
    except HTTPException:
        return []
    enabled = (setting("CASELOOP_SUPABASE_SOCIAL_PROVIDERS", "") or "").split(",")
    return [{"key": key, "label": label} for key, label in (("google", "Google"), ("apple", "Apple"))
            if key in {item.strip() for item in enabled}]


def social_authorization_url(provider: str, callback: str, challenge: str) -> str:
    query = urlencode({"provider": provider, "redirect_to": callback,
                       "code_challenge": challenge, "code_challenge_method": "s256"})
    return f"{project_url(social=True)}/auth/v1/authorize?{query}"


def exchange_social_code(code: str, verifier: str) -> dict:
    response = auth_request("POST", "token?grant_type=pkce", social=True,
                            body={"auth_code": code, "code_verifier": verifier})
    if not response.is_success:
        raise HTTPException(401, "Client social sign-in failed.")
    user = response.json().get("user")
    if not isinstance(user, dict):
        raise HTTPException(401, "Client social sign-in failed.")
    return user
