from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class FeeTerm(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    amount: Money


class Offer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    scope: str = Field(min_length=30, max_length=5000)
    fees: Money
    timeline: str = Field(min_length=1, max_length=160)
    feeSchedule: list[FeeTerm] = Field(default_factory=list, max_length=20)


class ProposalDecision(BaseModel):
    status: Literal["accepted", "declined"]
