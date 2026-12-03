from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal, get_args
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .account import read_account
from .database import with_rls
from .identity import get_identity_session

router = APIRouter(prefix="/v1/cases", tags=["cases"])

Category = Literal["Civil Law", "Criminal Law", "Family Law", "Property Law", "Corporate & Commercial",
                   "Labour & Employment", "Tax Law", "Intellectual Property", "Consumer Protection",
                   "Banking & Finance", "Environmental Law", "Cyber Law", "Constitutional Law",
                   "Immigration", "Arbitration & Mediation", "Other"]
City = Literal["Mumbai", "Delhi", "Bangalore", "Hyderabad", "Chennai", "Kolkata", "Pune", "Ahmedabad",
               "Jaipur", "Lucknow", "Chandigarh", "Kochi", "Indore", "Nagpur", "Bhopal", "Patna",
               "Guwahati", "Thiruvananthapuram"]
Assistance = Literal["Legal Consultation", "Court Representation", "Document Drafting", "Legal Notice",
                     "Contract Review", "Dispute Resolution", "Compliance Advisory", "Due Diligence", "Other"]


@router.get("/options")
def matter_options() -> dict[str, list[str]]:
    return {"category": list(get_args(Category)), "city": list(get_args(City)),
            "assistanceType": list(get_args(Assistance)), "urgency": ["low", "medium", "high", "critical"]}


class MatterInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=5, max_length=160)
    category: Category
    city: City
    assistanceType: Assistance
    urgency: Literal["low", "medium", "high", "critical"]
    description: str = Field(min_length=30, max_length=10000)
    existingCaseNumber: str | None = Field(None, max_length=64)


def require_session(request, response):
    session = get_identity_session(request.app.state.identity, request, response)
    if session is None:
        raise HTTPException(401, "Sign in to continue.")
    return session


def require_member_account(connection, session, *, client_only=False):
    account = read_account(connection, session)
    if not account or account.access != "ready" or account.role == "admin":
        raise HTTPException(403, "Case access is unavailable for this account.")
    if client_only and account.role != "client":
        raise HTTPException(403, "Only clients can post a matter.")


class PostedMatter(BaseModel):
    refId: str


@router.post("", status_code=201)
def post_matter(matter: MatterInput, request: Request, response: Response,
                idempotency_key: Annotated[UUID, Header()]) -> PostedMatter:
    session = require_session(request, response)
    client_id = session.user.id
    case_id = uuid5(client_id, f"post-matter/{idempotency_key}")
    fingerprint = sha256(matter.model_dump_json().encode()).hexdigest()
    with with_rls(request.app.state.database, client_id) as connection:
        require_member_account(connection, session, client_only=True)
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (int.from_bytes(case_id.bytes[:8], signed=True),))
        prior = connection.execute(
            "SELECT ref_id, metadata->>'request_hash' AS request_hash FROM cases "
            "JOIN timeline_events ON timeline_events.case_id = cases.id "
            "WHERE cases.id = %s AND timeline_events.category = 'job_posted'",
            (case_id,),
        ).fetchone()
        if prior:
            if prior["request_hash"] != fingerprint:
                raise HTTPException(409, "This submission key was already used for a different matter.")
            response.status_code = 200
            return PostedMatter(refId=prior["ref_id"])
        year = datetime.now(timezone.utc).year
        # Imported cases can already use a number issued by the new sequence.
        while True:
            number = connection.execute("SELECT nextval('app.case_reference_number') AS n").fetchone()["n"]
            reference = f"CL-{year}-{number:04d}"
            try:
                with connection.transaction():
                    connection.execute(
                        "INSERT INTO cases (id, ref_id, title, category, city, assistance_type, urgency, description, "
                        "existing_case_number, status, client_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'open',%s)",
                        (case_id, reference, matter.title, matter.category, matter.city, matter.assistanceType,
                         matter.urgency, matter.description, matter.existingCaseNumber, client_id),
                    )
            except UniqueViolation as error:
                if error.diag.constraint_name == "cases_ref_id_key":
                    continue
                raise HTTPException(409, "This submission key is unavailable.") from error
            break
        connection.execute(
            "INSERT INTO timeline_events (case_id, category, title, actor_user_id, metadata) "
            "VALUES (%s, 'job_posted', 'Matter posted', %s, %s)",
            (case_id, client_id, Jsonb({"request_hash": fingerprint})),
        )
        connection.execute("INSERT INTO events (case_id,user_id,name) VALUES (%s,%s,'job_posted')", (case_id, client_id))
        connection.execute("INSERT INTO audit_logs (entity_id,entity_type,actor_user_id,action) "
                           "VALUES (%s,'case',%s,'job_posted')", (str(case_id), client_id))
    return PostedMatter(refId=reference)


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


@router.get("/{reference}")
def matter_detail(reference: str, request: Request, response: Response) -> MatterDetail:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        matter = connection.execute(
            'SELECT id, ref_id AS "refId", title, status, category, city, assistance_type AS "assistanceType", '
            'urgency, description, existing_case_number AS "existingCaseNumber" FROM cases WHERE ref_id = %s',
            (reference,),
        ).fetchone()
        if not matter:
            raise HTTPException(404, "Matter unavailable.")
        timeline = connection.execute(
            'SELECT title, created_at AS "createdAt" FROM timeline_events WHERE case_id = %s ORDER BY created_at,id',
            (matter["id"],),
        ).fetchall()
        member = connection.execute("SELECT member_role FROM case_members WHERE case_id=%s AND user_id=%s",
                                    (matter["id"], session.user.id)).fetchone()
        return MatterDetail(**matter, memberRole=member["member_role"], timeline=timeline)
