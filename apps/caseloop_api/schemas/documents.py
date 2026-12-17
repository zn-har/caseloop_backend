from uuid import UUID

from pydantic import BaseModel, Field

from ..integrations.storage import MAX_FILE_BYTES


class FileInput(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f/\\]+$")
    size: int = Field(gt=0, le=MAX_FILE_BYTES)
    category: str = Field(default="Case file", min_length=1, max_length=80)


class CaseFile(FileInput):
    id: UUID


class UploadTicket(BaseModel):
    id: UUID
    url: str
