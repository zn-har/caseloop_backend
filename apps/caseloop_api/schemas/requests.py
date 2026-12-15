from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .advocates import Advocate

# What a request looks like to either party, derived from the stored status,
# the advocate's proposal and the expiry time.
RequestState = Literal["requested", "proposed", "accepted", "proposal_declined",
                       "declined", "withdrawn", "closed", "expired"]

# Fixed reasons tell the client something useful without a free-text reply
# that could carry advice before any engagement exists.
DeclineReason = Literal["At capacity", "Outside my practice area", "Conflict of interest",
                        "Not available in that city", "Other"]


class RankedAdvocate(Advocate):
    caseload: Literal["light", "moderate", "heavy"]
    matchReasons: list[str]
    requestState: RequestState | None


class RequestBatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    advocateIds: list[UUID] = Field(min_length=1, max_length=3)
    note: str | None = Field(default=None, max_length=500)


class SentRequest(BaseModel):
    id: UUID
    advocateId: UUID
    advocateName: str
    state: RequestState
    declineReason: str | None
    createdAt: datetime
    expiresAt: datetime


class Withdrawal(BaseModel):
    status: Literal["withdrawn"]


class Decline(BaseModel):
    status: Literal["declined"]
    reason: DeclineReason


class InboxRequest(BaseModel):
    id: UUID
    refId: str
    title: str
    category: str
    city: str
    assistanceType: str
    urgency: str
    clientName: str
    note: str | None
    description: str | None
    existingCaseNumber: str | None
    state: RequestState
    declineReason: str | None
    createdAt: datetime
    expiresAt: datetime
