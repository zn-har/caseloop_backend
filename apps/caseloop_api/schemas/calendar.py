from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field


class EntryInput(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    kind: Literal["hearing", "deadline", "task"]
    dueAt: AwareDatetime
    assignedTo: UUID | None = None
