from fastapi import APIRouter, Request, Response
from psycopg_pool import PoolTimeout
from pydantic import BaseModel

from .account import read_account
from .database import with_rls
from .identity import get_identity_session, session_error

router = APIRouter(prefix="/v1/cases", tags=["cases"])


class ClientName(BaseModel):
    name: str


class CaseSummary(BaseModel):
    refId: str
    title: str
    status: str


class ClientCases(BaseModel):
    user: ClientName
    cases: list[CaseSummary]


@router.get("", response_model=ClientCases, responses={401: {}, 403: {}, 503: {}})
def list_cases(request: Request, response: Response) -> ClientCases | Response:
    session = get_identity_session(request.app.state.identity, request, response)
    if session is None:
        return session_error(response, 401, "unauthorized")

    try:
        with with_rls(request.app.state.database, session.user.id) as connection:
            account = read_account(connection, session)
            if account is None or account.role == "admin" or account.access != "ready":
                return session_error(response, 403, "forbidden")
            cases = connection.execute(
                'SELECT ref_id AS "refId", title, status FROM cases '
                "ORDER BY last_activity_at DESC, ref_id",
            ).fetchall()
    except PoolTimeout:
        return session_error(response, 503, "database_unavailable")

    return ClientCases(user=ClientName(name=account.name), cases=cases)
