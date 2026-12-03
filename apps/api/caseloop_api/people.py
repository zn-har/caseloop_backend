from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .account import read_account
from .database import with_rls
from .matters import require_member_account, require_session

router = APIRouter(prefix="/v1", tags=["people"])


class Advocate(BaseModel):
    id: UUID
    name: str
    specialisations: list[str]
    cities: list[str]
    languages: list[str]
    experience: int
    bio: str | None
    qualifications: list[str]
    bar_council: str
    availability: str


@router.get("/advocates")
def directory(request: Request, response: Response, city: str = "", specialisation: str = "") -> list[Advocate]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        return connection.execute(
            "SELECT * FROM app.verified_advocates WHERE (%s = '' OR %s = ANY(cities)) "
            "AND (%s = '' OR %s = ANY(specialisations)) ORDER BY name, id",
            (city, city, specialisation, specialisation),
        ).fetchall()


@router.get("/advocates/{advocate_id}")
def advocate_profile(advocate_id: UUID, request: Request, response: Response) -> Advocate:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        profile = connection.execute("SELECT * FROM app.verified_advocates WHERE id = %s", (advocate_id,)).fetchone()
        if not profile:
            raise HTTPException(404, "Advocate unavailable.")
        return profile


def require_admin(connection, session):
    account = read_account(connection, session)
    if account is None or account.role != "admin" or account.access != "ready":
        raise HTTPException(403, "Administrator access required.")
    connection.execute("SELECT set_config('app.user_role','admin',true)")


class ManagedAccount(BaseModel):
    id: UUID
    name: str
    email: str
    role: str
    active: bool


@router.get("/admin/accounts")
def managed_accounts(request: Request, response: Response) -> list[ManagedAccount]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        return connection.execute("SELECT id, name, email, role, is_active AS active FROM users "
                                  "WHERE role <> 'admin' ORDER BY name,id").fetchall()


class AccountAccess(BaseModel):
    active: bool


@router.put("/admin/accounts/{account_id}")
def update_access(account_id: UUID, access: AccountAccess, request: Request, response: Response) -> AccountAccess:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        account = connection.execute("SELECT is_active FROM users WHERE id = %s AND role <> 'admin' FOR UPDATE",
                                     (account_id,)).fetchone()
        if not account:
            raise HTTPException(404, "Account unavailable.")
        if account["is_active"] != access.active:
            connection.execute("UPDATE users SET is_active = %s, updated_at = now() WHERE id = %s",
                               (access.active, account_id))
            if not access.active:
                connection.execute("DELETE FROM sessions WHERE user_id = %s", (account_id,))
            connection.execute("INSERT INTO audit_logs (entity_id,entity_type,actor_user_id,action) "
                               "VALUES (%s,'user',%s,%s)", (str(account_id), session.user.id,
                               "account_enabled" if access.active else "account_disabled"))
    return access
