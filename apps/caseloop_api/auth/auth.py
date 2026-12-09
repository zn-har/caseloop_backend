"""Fixture actors for local development. These identifiers are not credentials."""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg import Connection
from pydantic import BaseModel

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
    if not request.app.state.demo_enabled:
        return None
    actor_id = DEMO_ACTORS.get(request.cookies.get(DEMO_COOKIE, ""))
    return IdentitySession(user=SessionUser(id=actor_id)) if actor_id else None


def require_session(request, response):
    session = get_identity_session(request)
    if session is None:
        raise HTTPException(401, "Select a demo workspace to continue.")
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
