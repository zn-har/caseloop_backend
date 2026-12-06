from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ...auth.auth import require_session
from ...auth.permissions import require_admin
from ...core.database import with_rls

router = APIRouter(prefix="/v1/admin", tags=["admin"])


class ManagedAccount(BaseModel):
    id: UUID
    name: str
    email: str
    role: str
    active: bool


@router.get("/accounts")
def managed_accounts(request: Request, response: Response) -> list[ManagedAccount]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        return connection.execute("SELECT id, name, email, role, is_active AS active FROM users "
                                  "WHERE role <> 'admin' ORDER BY name,id").fetchall()


class AccountAccess(BaseModel):
    active: bool


@router.put("/accounts/{account_id}")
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


@router.get("/funnel")
def funnel(request: Request, response: Response) -> dict[str,int]:
    session = require_session(request, response)
    stages = ("job_posted", "proposal_sent", "proposal_accepted", "case_completed")
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        rows = connection.execute("SELECT name,count(DISTINCT case_id) AS cases FROM events "
                                  "WHERE name=ANY(%s) GROUP BY name", (list(stages),)).fetchall()
        return {**dict.fromkeys(stages, 0), **{row["name"]:row["cases"] for row in rows}}
