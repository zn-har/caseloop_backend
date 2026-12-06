from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal, get_args
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, ConfigDict, Field

from ...auth import auth
from ...auth.auth import read_account, require_session, session_error
from ...auth.permissions import member_case, member_transaction, require_member_account
from ...core.database import with_rls
from ...core.timeline import record_activity
from ...core.vocabularies import Assistance, Category, City

router = APIRouter(prefix="/v1/cases", tags=["cases"])


class ClientName(BaseModel):
    name: str


class CaseSummary(BaseModel):
    refId: str
    title: str
    status: str


class ClientCases(BaseModel):
    user: ClientName
    cases: list[CaseSummary]


@router.get("", response_model=ClientCases, responses={401: {}, 403: {}, 503: {}})
def list_cases(request: Request, response: Response) -> ClientCases | Response:
    session = auth.get_identity_session(request)
    if session is None:
        return session_error(response, 401, "unauthorized")

    try:
        with with_rls(request.app.state.database, session.user.id) as connection:
            account = read_account(connection, session)
            if account is None or account.role == "admin" or account.access != "ready":
                return session_error(response, 403, "forbidden")
            cases = connection.execute(
                'SELECT ref_id AS "refId", title, status FROM cases '
                "ORDER BY last_activity_at DESC, ref_id",
            ).fetchall()
    except PoolTimeout:
        return session_error(response, 503, "database_unavailable")

    return ClientCases(user=ClientName(name=account.name), cases=cases)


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


def membership(connection, case_id, user_id):
    return connection.execute("SELECT member_role FROM case_members WHERE case_id=%s AND user_id=%s",
                              (case_id,user_id)).fetchone()["member_role"]


@router.put("/{reference}")
def edit_matter(reference:str, matter:MatterInput, request:Request, response:Response) -> dict:
    with member_transaction(request,response) as (connection,user_id):
        case_id=member_case(connection,reference,lock=True)
        if membership(connection,case_id,user_id) != "client":
            raise HTTPException(403,"Only the posting client can edit the matter.")
        status=connection.execute("SELECT status FROM cases WHERE id=%s",(case_id,)).fetchone()["status"]
        if status not in ("draft","open"):
            raise HTTPException(409,"Matter details are locked once proposals arrive.")
        connection.execute("UPDATE cases SET title=%s,category=%s,city=%s,assistance_type=%s,urgency=%s,"
                           "description=%s,existing_case_number=%s,updated_at=now() WHERE id=%s",
                           (matter.title,matter.category,matter.city,matter.assistanceType,matter.urgency,
                            matter.description,matter.existingCaseNumber,case_id))
        return {"refId":reference}


class StatusChange(BaseModel):
    status: Literal["open", "active", "on_hold", "closed", "cancelled"]


@router.put("/{reference}/status")
def change_status(reference: str, change: StatusChange, request: Request, response: Response) -> StatusChange:
    transitions = {"draft":{"open","cancelled"}, "open":{"cancelled"}, "in_review":{"cancelled"},
                   "engaged":{"active","on_hold","cancelled"}, "on_hold":{"active","cancelled"},
                   "active":{"closed","on_hold","cancelled"}}
    with member_transaction(request,response) as (connection,user_id):
        case_id = member_case(connection,reference,lock=True)
        role = membership(connection,case_id,user_id)
        if role == "observer" or (change.status in ("active","closed","on_hold") and role != "advocate"):
            raise HTTPException(403,"Only the engaged advocate can manage work on this matter.")
        current = connection.execute("SELECT status FROM cases WHERE id=%s",(case_id,)).fetchone()["status"]
        if current == change.status:
            return change
        if change.status not in transitions.get(current,set()):
            raise HTTPException(409,"This status change is unavailable.")
        action = {"closed":"case_completed","open":"job_posted"}.get(change.status,"case_"+change.status)
        connection.execute("UPDATE cases SET status=%s,updated_at=now() WHERE id=%s",(change.status,case_id))
        record_activity(connection,case_id,user_id,action,"Matter "+change.status.replace("_"," "))
        connection.execute("INSERT INTO audit_logs(entity_id,entity_type,action,actor_user_id) VALUES(%s,'case',%s,%s)",
                           (str(case_id),action,user_id))
        connection.execute("INSERT INTO events(case_id,name,user_id) VALUES(%s,%s,%s)",(case_id,action,user_id))
        return change
