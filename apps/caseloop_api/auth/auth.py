"""Who is calling: a signed-in session, or a fixture actor in local demo mode.

Demo identifiers are not credentials; demo mode refuses to start in production.
"""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg import Connection
from pydantic import BaseModel

from ..db.database import with_service
from .sessions import cookie_name, find_session

DemoRole = Literal["client", "lawyer"]
DEMO_ACTORS = {
    "client": UUID("a5e10000-0000-4000-8000-000000000001"),
    "lawyer": UUID("a5e10000-0000-4000-8000-000000000002"),
}
DEMO_COOKIE = "caseloop_demo_role"


class SessionUser(BaseModel):
    id: UUID


class IdentitySession(BaseModel):
    user: SessionUser


def session_error(response, status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def get_identity_session(request: Request) -> IdentitySession | None:
    if request.app.state.demo_enabled and DEMO_COOKIE in request.cookies:
        actor_id = DEMO_ACTORS.get(request.cookies[DEMO_COOKIE])
        return IdentitySession(user=SessionUser(id=actor_id)) if actor_id else None
    if cookie_name() not in request.cookies:
        return None
    with with_service(request.app.state.database) as connection:
        session = find_session(connection, request)
    # A password without its second factor is not a session yet.
    if session is None or not session["mfa_verified"]:
        return None
    return IdentitySession(user=SessionUser(id=session["user_id"]))


def require_session(request, response):
    session = get_identity_session(request)
    if session is None:
        raise HTTPException(401, "Sign in to continue.")
    return session


class Account(BaseModel):
    name: str
    role: Literal["client", "lawyer", "admin"]
    access: Literal["ready"]


def read_account(connection: Connection, session: IdentitySession) -> Account | None:
    account = connection.execute(
        "SELECT name, role FROM users WHERE id = %s AND is_active AND email_verified",
        (session.user.id,),
    ).fetchone()
    if account is None:
        return None
    return Account(name=account["name"], role=account["role"], access="ready")
