from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ...auth.auth import require_session
from ...auth.permissions import require_member_account
from ...core.database import with_rls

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
