"""Resolve the caller from their signed-in Caseloop session."""
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg import Connection
from pydantic import BaseModel

from ..db.database import with_service
from .sessions import cookie_name, find_session

class SessionUser(BaseModel):
    id: UUID


class IdentitySession(BaseModel):
    user: SessionUser


def session_error(response, status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def get_identity_session(request: Request) -> IdentitySession | None:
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
