from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.vocabularies import Category, City
from ..integrations.storage import MAX_FILE_BYTES


class ReviewState(BaseModel):
    status: str
    note: str | None = None


class ProofSize(BaseModel):
    size: int = Field(gt=0, le=MAX_FILE_BYTES)


class Credentials(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    barRegistration: str = Field(min_length=3, max_length=64)
    barCouncil: str = Field(min_length=3, max_length=160)
    specialisation: Category
    city: City
    experience: int = Field(ge=0, le=60)
    language: str = Field(min_length=2, max_length=80)
    bio: str = Field(default="", max_length=2000)


class Decision(BaseModel):
    status: Literal["verified", "rejected"]
    note: str = Field(min_length=1, max_length=2000)
