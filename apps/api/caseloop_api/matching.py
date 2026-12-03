from contextlib import contextmanager
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from psycopg.errors import CheckViolation, InsufficientPrivilege, UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .database import with_rls
from .files import member_case
from .matters import require_member_account, require_session

router = APIRouter(prefix="/v1", tags=["matching"])


@contextmanager
def member_transaction(request, response):
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        yield connection, session.user.id


@router.get("/jobs")
def open_jobs(request: Request, response: Response) -> list[dict]:
    with member_transaction(request, response) as (connection, user_id):
        return connection.execute(
            "SELECT j.*, p.status AS proposal_status FROM app.open_jobs j LEFT JOIN proposals p "
            "ON p.case_id=j.id AND p.lawyer_id=%s ORDER BY ref_id DESC", (user_id,),
        ).fetchall()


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


@router.post("/jobs/{case_id}/proposals")
def propose(case_id: UUID, offer: Offer, request: Request, response: Response,
            idempotency_key: Annotated[UUID, Header()]) -> dict:
    with member_transaction(request, response) as (connection, lawyer_id):
        proposal_id = uuid5(lawyer_id, f"proposal/{case_id}/{idempotency_key}")
        fees = int(offer.fees * 100)
        terms = [term.model_dump(mode="json") for term in offer.feeSchedule]
        prior = connection.execute("SELECT scope,fees_paise,timeline,fee_schedule FROM proposals WHERE id=%s",
                                   (proposal_id,)).fetchone()
        if prior:
            if tuple(prior.values()) != (offer.scope, fees, offer.timeline, terms):
                raise HTTPException(409, "Submission details changed.")
            return {"id": proposal_id}
        if not connection.execute("SELECT id FROM app.open_jobs WHERE id=%s", (case_id,)).fetchone():
            raise HTTPException(404, "Job unavailable.")
        try:
            connection.execute("INSERT INTO proposals(id,case_id,lawyer_id,scope,fees_paise,timeline,fee_schedule) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                               (proposal_id, case_id, lawyer_id, offer.scope, fees, offer.timeline, Jsonb(terms)))
        except (UniqueViolation, CheckViolation, InsufficientPrivilege) as error:
            raise HTTPException(409, "A proposal already exists or the job is no longer open.") from error
        return {"id": proposal_id}


@router.get("/cases/{reference}/proposals")
def proposals(reference: str, request: Request, response: Response) -> list[dict]:
    with member_transaction(request, response) as (connection, _):
        case_id = member_case(connection, reference)
        return connection.execute("SELECT p.id,p.scope,p.fees_paise,p.timeline,p.fee_schedule,p.status,"
                                  "a.name FROM proposals p LEFT JOIN app.verified_advocates a ON a.id=p.lawyer_id "
                                  "WHERE p.case_id=%s ORDER BY p.created_at,p.id", (case_id,)).fetchall()


class ProposalDecision(BaseModel):
    status: Literal["accepted", "declined"]


@router.put("/cases/{reference}/proposals/{proposal_id}")
def decide_proposal(reference: str, proposal_id: UUID, decision: ProposalDecision,
                    request: Request, response: Response) -> ProposalDecision:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        client = connection.execute("SELECT 1 FROM case_members WHERE case_id=%s AND user_id=%s AND member_role='client'",
                                    (case_id, user_id)).fetchone()
        if not client:
            raise HTTPException(403, "Only the posting client can decide a proposal.")
        proposal = connection.execute("SELECT status,lawyer_id FROM proposals WHERE case_id=%s AND id=%s FOR UPDATE",
                                      (case_id, proposal_id)).fetchone()
        if not proposal:
            raise HTTPException(404, "Proposal unavailable.")
        if proposal["status"] == decision.status:
            return decision
        if proposal["status"] != "submitted":
            raise HTTPException(409, "Proposal already decided.")
        if decision.status == "accepted" and not connection.execute(
            "SELECT 1 FROM app.verified_advocates WHERE id=%s", (proposal["lawyer_id"],),
        ).fetchone():
            raise HTTPException(409, "Advocate unavailable.")
        try:
            connection.execute("UPDATE proposals SET status=%s WHERE id=%s", (decision.status, proposal_id))
        except CheckViolation as error:
            raise HTTPException(409, "This matter is no longer open.") from error
        if decision.status == "accepted":
            connection.execute("UPDATE proposals SET status='declined' WHERE case_id=%s AND status='submitted'", (case_id,))
        action = "proposal_" + decision.status
        connection.execute("INSERT INTO timeline_events(case_id,category,title,actor_user_id) VALUES(%s,%s,%s,%s)",
                           (case_id, action, "Proposal " + decision.status, user_id))
        connection.execute("INSERT INTO audit_logs(entity_id,entity_type,actor_user_id,action) VALUES(%s,'proposal',%s,%s)",
                           (str(proposal_id), user_id, action))
        connection.execute("INSERT INTO events(case_id,user_id,name) VALUES(%s,%s,%s)", (case_id, user_id, action))
        return decision
