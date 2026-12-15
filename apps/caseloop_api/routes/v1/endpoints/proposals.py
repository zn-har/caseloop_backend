"""Proposals: an asked advocate's terms, and the client's decision on them.
Advocates send proposals in reply to a direct request (see requests.py)."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.errors import CheckViolation

from ....auth.permissions import member_case, member_transaction
from ....schemas.proposals import ProposalDecision

router = APIRouter(tags=["matching"])


@router.get("/cases/{reference}/proposals")
def proposals(reference: str, request: Request, response: Response) -> list[dict]:
    with member_transaction(request, response) as (connection, _):
        case_id = member_case(connection, reference)
        return connection.execute("SELECT p.id,p.scope,p.fees_paise,p.timeline,p.fee_schedule,p.status,"
                                  "a.name FROM proposals p LEFT JOIN app.verified_advocates a ON a.id=p.lawyer_id "
                                  "WHERE p.case_id=%s ORDER BY p.created_at,p.id", (case_id,)).fetchall()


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
