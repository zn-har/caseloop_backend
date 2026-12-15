from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response

from ....auth.auth import require_session
from ....auth.permissions import require_member_account
from ....db.database import with_rls
from ....schemas.advocates import Advocate

router = APIRouter(tags=["people"])


@router.get("/advocates")
def directory(request: Request, response: Response, city: str = "", specialisation: str = "",
              min_experience: int = Query(0, ge=0, le=60)) -> list[Advocate]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        return connection.execute(
            "SELECT * FROM app.verified_advocates WHERE (%s = '' OR %s = ANY(cities)) "
            "AND (%s = '' OR %s = ANY(specialisations)) AND experience >= %s "
            "ORDER BY experience DESC, name, id",
            (city, city, specialisation, specialisation, min_experience),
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
