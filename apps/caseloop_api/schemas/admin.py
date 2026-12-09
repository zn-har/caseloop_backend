from uuid import UUID

from pydantic import BaseModel


class ManagedAccount(BaseModel):
    id: UUID
    name: str
    email: str
    role: str
    active: bool


class AccountAccess(BaseModel):
    active: bool
