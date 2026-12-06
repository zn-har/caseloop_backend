from fastapi import APIRouter, Request, Response
from psycopg_pool import PoolTimeout

from ...auth import auth
from ...auth.auth import Account, read_account, session_error
from ...core.database import with_rls

router = APIRouter(prefix="/v1/account", tags=["account"])


@router.get("", response_model=Account, responses={401: {}, 403: {}, 503: {}})
def current_account(request: Request, response: Response) -> Account | Response:
    session = auth.get_identity_session(request)
    if session is None:
        return session_error(response, 401, "unauthorized")

    try:
        with with_rls(request.app.state.database, session.user.id) as connection:
            account = read_account(connection, session)
    except PoolTimeout:
        return session_error(response, 503, "database_unavailable")

    return account if account else session_error(response, 403, "forbidden")
