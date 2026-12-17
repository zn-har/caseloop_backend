"""Direct requests: a client asks chosen advocates to take on a matter.

The flow, in product terms:
  1. The client sees verified advocates ranked for their matter.
  2. The client asks up to MAX_OPEN_REQUESTS of them at once.
  3. Each advocate either declines or replies with terms (a proposal).
  4. The client accepts one proposal (see proposals.py); every other request closes.
"""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from psycopg.errors import CheckViolation, InsufficientPrivilege, UniqueViolation
from psycopg.types.json import Jsonb

from ....auth.permissions import member_case, member_transaction
from ....core.ranking import Candidate, Matter, is_eligible, rank_advocates
from ....core.timeline import record_activity
from ....schemas.advocates import Advocate
from ....schemas.proposals import Offer
from ....schemas.requests import (
    Decline,
    InboxRequest,
    RankedAdvocate,
    RequestBatch,
    SentRequest,
    Withdrawal,
)

router = APIRouter(tags=["matching"])

# Three keeps each request worth an advocate's attention. Leads sent to ten
# advocates at once teach advocates to ignore leads.
MAX_OPEN_REQUESTS = 3

# Urgent matters cannot wait three days for a reply.
REPLY_WINDOW = {"critical": timedelta(hours=24), "high": timedelta(hours=48)}
DEFAULT_REPLY_WINDOW = timedelta(hours=72)

LIVE_STATES = {"requested", "proposed"}
ADVOCATE_FIELDS = tuple(Advocate.model_fields)


def state_of(row, now: datetime) -> str:
    """How a request reads to both parties right now."""
    if row["status"] != "requested":
        return row["status"]
    proposal = row["proposal_status"]
    if proposal == "submitted":
        return "proposed"
    if proposal == "accepted":
        return "accepted"
    if proposal is not None:
        return "proposal_declined"
    return "expired" if row["expires_at"] <= now else "requested"


def require_case_client(connection, case_id, user_id):
    member = connection.execute(
        "SELECT 1 FROM case_members WHERE case_id=%s AND user_id=%s AND member_role='client'",
        (case_id, user_id),
    ).fetchone()
    if not member:
        raise HTTPException(403, "Only the client who posted this matter can request advocates.")


def matter_taking_requests(connection, case_id) -> Matter:
    row = connection.execute(
        "SELECT status, category, city, assistance_type, urgency FROM cases WHERE id=%s", (case_id,),
    ).fetchone()
    if row["status"] not in ("open", "in_review"):
        raise HTTPException(409, "This matter is no longer taking requests.")
    return Matter(category=row["category"], city=row["city"],
                  assistance_type=row["assistance_type"], urgency=row["urgency"])


def requests_on_matter(connection, case_id):
    return connection.execute(
        "SELECT r.id, r.lawyer_id, r.status, r.decline_reason, r.created_at, r.expires_at, "
        "p.status AS proposal_status, coalesce(a.name, 'Advocate') AS advocate_name "
        "FROM engagement_requests r "
        "LEFT JOIN proposals p ON p.case_id=r.case_id AND p.lawyer_id=r.lawyer_id "
        "LEFT JOIN app.verified_advocates a ON a.id=r.lawyer_id "
        "WHERE r.case_id=%s ORDER BY r.created_at, r.id",
        (case_id,),
    ).fetchall()


def candidates(connection, only_ids=None) -> dict[UUID, dict]:
    query = ("SELECT a.*, l.active_cases, l.waiting_requests FROM app.verified_advocates a "
             "JOIN app.advocate_caseloads() l ON l.lawyer_id = a.id")
    rows = (connection.execute(query + " WHERE a.id = ANY(%s)", (list(only_ids),)) if only_ids is not None
            else connection.execute(query)).fetchall()
    return {row["id"]: row for row in rows}


def as_candidate(row) -> Candidate:
    return Candidate(id=str(row["id"]), name=row["name"], specialisations=row["specialisations"],
                     cities=row["cities"], experience=row["experience"], availability=row["availability"],
                     active_cases=row["active_cases"], waiting_requests=row["waiting_requests"])


def as_sent_request(row, now) -> SentRequest:
    return SentRequest(id=row["id"], advocateId=row["lawyer_id"], advocateName=row["advocate_name"],
                       state=state_of(row, now), declineReason=row["decline_reason"],
                       createdAt=row["created_at"], expiresAt=row["expires_at"])


def record_request_event(connection, case_id, user_id, request_id, action, title):
    record_activity(connection, case_id, user_id, action, title)
    connection.execute("INSERT INTO audit_logs(entity_id,entity_type,action,actor_user_id) "
                       "VALUES(%s,'engagement_request',%s,%s)", (str(request_id), action, user_id))
    connection.execute("INSERT INTO events(case_id,user_id,name) VALUES(%s,%s,%s)", (case_id, user_id, action))


# ── Client side ──────────────────────────────────────────────────────────────

@router.get("/cases/{reference}/advocates")
def ranked_advocates(reference: str, request: Request, response: Response) -> list[RankedAdvocate]:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference)
        require_case_client(connection, case_id, user_id)
        matter = matter_taking_requests(connection, case_id)
        now = datetime.now(timezone.utc)
        asked = {row["lawyer_id"]: state_of(row, now) for row in requests_on_matter(connection, case_id)}
        rows = candidates(connection)
        matches = rank_advocates(matter, [as_candidate(row) for row in rows.values()])
        return [
            RankedAdvocate(**{field: rows[UUID(match.candidate.id)][field] for field in ADVOCATE_FIELDS},
                           caseload=match.caseload, matchReasons=match.reasons,
                           requestState=asked.get(UUID(match.candidate.id)))
            for match in matches
        ]


@router.get("/cases/{reference}/requests")
def sent_requests(reference: str, request: Request, response: Response) -> list[SentRequest]:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference)
        require_case_client(connection, case_id, user_id)
        now = datetime.now(timezone.utc)
        return [as_sent_request(row, now) for row in requests_on_matter(connection, case_id)]


@router.post("/cases/{reference}/requests")
def send_requests(reference: str, batch: RequestBatch, request: Request, response: Response) -> list[SentRequest]:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        require_case_client(connection, case_id, user_id)
        matter = matter_taking_requests(connection, case_id)
        now = datetime.now(timezone.utc)
        existing = {row["lawyer_id"]: row for row in requests_on_matter(connection, case_id)}
        wanted = list(dict.fromkeys(batch.advocateIds))

        # Asking the same advocate twice is a harmless retry while the request is live.
        # After a decline, withdrawal or lapse, the answer stands.
        if any(state_of(existing[a], now) not in LIVE_STATES for a in wanted if a in existing):
            raise HTTPException(409, "You have already asked one of these advocates about this matter.")
        new_ids = [a for a in wanted if a not in existing]
        open_count = sum(state_of(row, now) in LIVE_STATES for row in existing.values())
        if open_count + len(new_ids) > MAX_OPEN_REQUESTS:
            raise HTTPException(409, f"A matter can have {MAX_OPEN_REQUESTS} open requests at a time. "
                                     "Withdraw one or wait for a reply.")

        found = candidates(connection, new_ids)
        for advocate_id in new_ids:
            row = found.get(advocate_id)
            if row is None or not is_eligible(matter, as_candidate(row)):
                raise HTTPException(422, "One of these advocates is not taking matters like this one.")

        expires_at = now + REPLY_WINDOW.get(matter.urgency, DEFAULT_REPLY_WINDOW)
        for advocate_id in new_ids:
            request_id = uuid5(case_id, f"request/{advocate_id}")
            connection.execute(
                "INSERT INTO engagement_requests(id,case_id,lawyer_id,note,expires_at) VALUES(%s,%s,%s,%s,%s)",
                (request_id, case_id, advocate_id, batch.note, expires_at),
            )
            # Generic on purpose: an advocate engaged later must not learn who else was asked.
            record_request_event(connection, case_id, user_id, request_id, "request_sent", "Request sent to an advocate")
        if new_ids:
            connection.execute("UPDATE cases SET status='in_review',updated_at=now() WHERE id=%s AND status='open'",
                               (case_id,))
        return [as_sent_request(row, now) for row in requests_on_matter(connection, case_id)]


@router.put("/cases/{reference}/requests/{request_id}")
def withdraw_request(reference: str, request_id: UUID, withdrawal: Withdrawal,
                     request: Request, response: Response) -> Withdrawal:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        require_case_client(connection, case_id, user_id)
        now = datetime.now(timezone.utc)
        row = next((r for r in requests_on_matter(connection, case_id) if r["id"] == request_id), None)
        if row is None:
            raise HTTPException(404, "Request unavailable.")
        state = state_of(row, now)
        if state == "withdrawn":
            return withdrawal
        if state != "requested":
            raise HTTPException(409, "Only a request still waiting for a reply can be withdrawn.")
        connection.execute("UPDATE engagement_requests SET status='withdrawn',responded_at=now() WHERE id=%s",
                           (request_id,))
        record_request_event(connection, case_id, user_id, request_id, "request_withdrawn", "Request withdrawn")
        return withdrawal


# ── Advocate side ────────────────────────────────────────────────────────────

def inbox_state(row, now) -> str:
    state = state_of(row, now)
    # Once the client stops choosing (cancelled, or hired someone), nothing is pending for this advocate.
    if state in ("requested", "proposed", "proposal_declined") and row["case_status"] not in ("open", "in_review"):
        return "closed"
    return state


def as_inbox_request(row, now) -> InboxRequest:
    return InboxRequest(
        id=row["request_id"], refId=row["ref_id"], title=row["title"], category=row["category"], city=row["city"],
        assistanceType=row["assistance_type"], urgency=row["urgency"], clientName=row["client_name"],
        note=row["note"], description=row["description"], existingCaseNumber=row["existing_case_number"],
        state=inbox_state(row, now), declineReason=row["decline_reason"],
        createdAt=row["created_at"], expiresAt=row["expires_at"],
    )


def read_inbox_request(connection, request_id):
    row = connection.execute("SELECT * FROM app.requested_matters WHERE request_id=%s", (request_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Request unavailable.")
    return row


@router.get("/requests")
def request_inbox(request: Request, response: Response) -> list[InboxRequest]:
    with member_transaction(request, response) as (connection, _):
        now = datetime.now(timezone.utc)
        inbox = [as_inbox_request(row, now) for row in connection.execute("SELECT * FROM app.requested_matters")]
        # Requests waiting on this advocate come first, soonest to lapse at the top.
        waiting = sorted((r for r in inbox if r.state == "requested"), key=lambda r: (r.expiresAt, r.id))
        others = sorted((r for r in inbox if r.state != "requested"), key=lambda r: (r.createdAt, r.id), reverse=True)
        return waiting + others


@router.get("/requests/{request_id}")
def inbox_request(request_id: UUID, request: Request, response: Response) -> InboxRequest:
    with member_transaction(request, response) as (connection, _):
        return as_inbox_request(read_inbox_request(connection, request_id), datetime.now(timezone.utc))


@router.put("/requests/{request_id}")
def decline_request(request_id: UUID, decline: Decline, request: Request, response: Response) -> Decline:
    with member_transaction(request, response) as (connection, _):
        row = read_inbox_request(connection, request_id)
        state = inbox_state(row, datetime.now(timezone.utc))
        if state == "declined":
            return decline
        if state != "requested":
            raise HTTPException(409, "This request can no longer be declined.")
        updated = connection.execute(
            "UPDATE engagement_requests SET status='declined',decline_reason=%s,responded_at=now() "
            "WHERE id=%s AND status='requested'", (decline.reason, request_id),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "This request can no longer be declined.")
        return decline


@router.post("/requests/{request_id}/proposal")
def propose(request_id: UUID, offer: Offer, request: Request, response: Response,
            idempotency_key: Annotated[UUID, Header()]) -> dict:
    with member_transaction(request, response) as (connection, lawyer_id):
        row = read_inbox_request(connection, request_id)
        case_id = row["case_id"]
        proposal_id = uuid5(lawyer_id, f"proposal/{case_id}/{idempotency_key}")
        fees = int(offer.fees * 100)
        terms = [term.model_dump(mode="json") for term in offer.feeSchedule]
        prior = connection.execute("SELECT scope,fees_paise,timeline,fee_schedule FROM proposals WHERE id=%s",
                                   (proposal_id,)).fetchone()
        if prior:
            if tuple(prior.values()) != (offer.scope, fees, offer.timeline, terms):
                raise HTTPException(409, "Submission details changed.")
            return {"id": proposal_id}
        if inbox_state(row, datetime.now(timezone.utc)) != "requested":
            raise HTTPException(409, "This request is no longer open for a proposal.")
        try:
            connection.execute("INSERT INTO proposals(id,case_id,lawyer_id,scope,fees_paise,timeline,fee_schedule) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                               (proposal_id, case_id, lawyer_id, offer.scope, fees, offer.timeline, Jsonb(terms)))
        except (UniqueViolation, CheckViolation, InsufficientPrivilege) as error:
            raise HTTPException(409, "A proposal already exists or the request is no longer open.") from error
        return {"id": proposal_id}
