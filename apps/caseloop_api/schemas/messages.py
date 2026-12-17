from uuid import UUID

from pydantic import BaseModel, Field


class MessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class ReadMessages(BaseModel):
    ids: list[UUID] = Field(max_length=500)
