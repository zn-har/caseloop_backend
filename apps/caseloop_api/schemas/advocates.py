from uuid import UUID

from pydantic import BaseModel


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
