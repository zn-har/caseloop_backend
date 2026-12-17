from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.vocabularies import Assistance, Category, City


class ClientName(BaseModel):
    name: str


class CaseSummary(BaseModel):
    refId: str
    title: str
    status: str


class ClientCases(BaseModel):
    user: ClientName
    cases: list[CaseSummary]


class MatterInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=5, max_length=160)
    category: Category
    city: City
    assistanceType: Assistance
    urgency: Literal["low", "medium", "high", "critical"]
    description: str = Field(min_length=30, max_length=10000)
    existingCaseNumber: str | None = Field(None, max_length=64)


class PostedMatter(BaseModel):
    refId: str


class TimelineEntry(BaseModel):
    title: str
    createdAt: datetime


class MatterDetail(BaseModel):
    memberRole: str
    refId: str
    title: str
    status: str
    category: str
    city: str
    assistanceType: str
    urgency: str
    description: str
    existingCaseNumber: str | None
    timeline: list[TimelineEntry]


class StatusChange(BaseModel):
    status: Literal["open", "active", "on_hold", "closed", "cancelled"]
