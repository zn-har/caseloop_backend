"""Role and case-membership checks. Row-level security still applies underneath."""
from contextlib import contextmanager

from fastapi import HTTPException

from ..core.database import with_rls
from .auth import read_account, require_session


def require_member_account(connection, session, *, client_only=False):
    account = read_account(connection, session)
    if not account or account.access != "ready" or account.role == "admin":
        raise HTTPException(403, "Case access is unavailable for this account.")
    if client_only and account.role != "client":
        raise HTTPException(403, "Only clients can post a matter.")


def require_admin(connection, session):
    account = read_account(connection, session)
    if account is None or account.role != "admin" or account.access != "ready":
        raise HTTPException(403, "Administrator access required.")
    connection.execute("SELECT set_config('app.user_role','admin',true)")


def require_lawyer(connection, session):
    account = read_account(connection, session)
    if not account or account.role != "lawyer" or account.access != "ready":
        raise HTTPException(403, "Sign in with a verified lawyer session.")


@contextmanager
def member_transaction(request, response):
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        yield connection, session.user.id


def member_case(connection, reference, *, lock=False):
    query = "SELECT id FROM cases WHERE ref_id = %s"
    case = connection.execute(query + (" FOR UPDATE" if lock else ""), (reference,)).fetchone()
    if not case:
        raise HTTPException(404, "Matter unavailable.")
    return case["id"]
