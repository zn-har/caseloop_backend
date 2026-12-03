from typing import Literal

from fastapi import APIRouter, Request, Response
from psycopg import Connection
from psycopg_pool import PoolTimeout
from pydantic import BaseModel

from .database import with_rls
from .identity import IdentitySession, get_identity_session, session_error

router = APIRouter(prefix="/v1/account", tags=["account"])


class Account(BaseModel):
    name: str
    role: Literal["client", "lawyer", "admin"]
    # Authenticator (TOTP) enforcement is archived (archive/authenticator), so every
    # signed-in account is "ready". The field and the routers' `access != "ready"`
    # gates stay so restoring MFA means widening this type, not re-adding checks.
    access: Literal["ready"]


def read_account(connection: Connection, session: IdentitySession) -> Account | None:
    account = connection.execute(
        "SELECT name, role FROM users WHERE id = %s AND is_active AND email_verified",
        (session.user.id,),
    ).fetchone()
    if account is None:
        return None
    return Account(name=account["name"], role=account["role"], access="ready")


@router.get("", response_model=Account, responses={401: {}, 403: {}, 503: {}})
def current_account(request: Request, response: Response) -> Account | Response:
    session = get_identity_session(request.app.state.identity, request, response)
    if session is None:
        return session_error(response, 401, "unauthorized")

    try:
        with with_rls(request.app.state.database, session.user.id) as connection:
            account = read_account(connection, session)
    except PoolTimeout:
        return session_error(response, 503, "database_unavailable")

    return account if account else session_error(response, 403, "forbidden")
