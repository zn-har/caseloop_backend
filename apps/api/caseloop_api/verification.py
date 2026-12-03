from typing import Literal
from uuid import UUID, uuid5

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .account import read_account
from .database import with_rls
from .files import MAX_FILE_BYTES, SIGNED_URL_SECONDS, storage_bucket, storage_client
from .matters import Category, City, require_session
from .people import require_admin

router = APIRouter(prefix="/v1", tags=["advocate verification"])


def require_lawyer(connection, session):
    account = read_account(connection, session)
    if not account or account.role != "lawyer" or account.access != "ready":
        raise HTTPException(403, "Sign in with a verified lawyer session.")


def review_record(connection, lawyer_id):
    return connection.execute(
        "SELECT verification_status AS status, verification_note AS note, reviewed_at, proof_document_key "
        "FROM lawyer_profiles WHERE user_id=%s", (lawyer_id,),
    ).fetchone()


def next_proof_key(lawyer_id, record):
    if record and record["status"] not in ("unverified", "rejected"):
        raise HTTPException(409, "This profile has already been submitted.")
    revision = str(record["reviewed_at"]) if record else "first"
    return f"verification/{lawyer_id}/{uuid5(lawyer_id, revision)}"


class ReviewState(BaseModel):
    status: str
    note: str | None = None


@router.get("/verification")
def own_review(request: Request, response: Response) -> ReviewState:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_lawyer(connection, session)
        record = review_record(connection, session.user.id)
        return ReviewState(**record) if record else ReviewState(status="unverified")


class ProofSize(BaseModel):
    size: int = Field(gt=0, le=MAX_FILE_BYTES)


@router.post("/verification/proof")
def proof_ticket(file: ProofSize, request: Request, response: Response) -> dict[str, str]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_lawyer(connection, session)
        key = next_proof_key(session.user.id, review_record(connection, session.user.id))
        bucket = storage_bucket()
        return {"url": storage_client().generate_presigned_url("put_object", Params={
            "Bucket": bucket, "Key": key, "ContentLength": file.size, "IfNoneMatch": "*",
        }, ExpiresIn=SIGNED_URL_SECONDS)}


class Credentials(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    barRegistration: str = Field(min_length=3, max_length=64)
    barCouncil: str = Field(min_length=3, max_length=160)
    specialisation: Category
    city: City
    experience: int = Field(ge=0, le=60)
    language: str = Field(min_length=2, max_length=80)
    bio: str = Field(default="", max_length=2000)


def record_transition(connection, lawyer_id, actor_id, action):
    connection.execute("INSERT INTO audit_logs (entity_type,entity_id,actor_user_id,action) "
                       "VALUES ('lawyer_profile',%s,%s,%s)", (str(lawyer_id), actor_id, action))
    connection.execute("INSERT INTO events (user_id,name) VALUES (%s,%s)", (lawyer_id, action))


@router.put("/verification")
def submit_credentials(profile: Credentials, request: Request, response: Response) -> ReviewState:
    session = require_session(request, response)
    lawyer_id = session.user.id
    with with_rls(request.app.state.database, lawyer_id) as connection:
        require_lawyer(connection, session)
        connection.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (lawyer_id,))
        record = review_record(connection, lawyer_id)
        if record and record["status"] == "pending":
            return ReviewState(**record)
        key = next_proof_key(lawyer_id, record)
        bucket = storage_bucket()
        try:
            storage_client().head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise HTTPException(409, "Upload your registration proof first.") from error
            raise HTTPException(503, "Document storage is unavailable.") from error
        connection.execute(
            "INSERT INTO lawyer_profiles (user_id,bar_registration,bar_council,specialisations,cities,experience,"
            "languages,bio,proof_document_key,verification_status,submitted_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',now()) ON CONFLICT (user_id) DO UPDATE SET "
            "bar_registration=excluded.bar_registration,bar_council=excluded.bar_council,"
            "specialisations=excluded.specialisations,cities=excluded.cities,experience=excluded.experience,"
            "languages=excluded.languages,bio=excluded.bio,proof_document_key=excluded.proof_document_key,"
            "verification_status='pending',verification_note=NULL,submitted_at=now(),updated_at=now()",
            (lawyer_id, profile.barRegistration, profile.barCouncil, [profile.specialisation], [profile.city],
             profile.experience, [profile.language], profile.bio, key),
        )
        record_transition(connection, lawyer_id, lawyer_id, "verification_submitted")
        return ReviewState(status="pending")


@router.get("/admin/verifications")
def review_queue(request: Request, response: Response) -> list[dict]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        return connection.execute(
            "SELECT user_id AS id,name,bar_registration,bar_council FROM lawyer_profiles "
            "JOIN users ON users.id=user_id WHERE verification_status='pending' AND is_active ORDER BY submitted_at",
        ).fetchall()


@router.get("/admin/verifications/{lawyer_id}/proof")
def read_proof(lawyer_id: UUID, request: Request, response: Response) -> dict[str, str]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        profile = review_record(connection, lawyer_id)
        if not profile or not profile["proof_document_key"] or profile["status"] != "pending":
            raise HTTPException(404, "Proof unavailable.")
        bucket = storage_bucket()
        return {"url": storage_client().generate_presigned_url("get_object", Params={
            "Bucket": bucket, "Key": profile["proof_document_key"], "ResponseContentDisposition": "attachment",
        }, ExpiresIn=SIGNED_URL_SECONDS)}


class Decision(BaseModel):
    status: Literal["verified", "rejected"]
    note: str = Field(min_length=1, max_length=2000)


@router.put("/admin/verifications/{lawyer_id}")
def decide_review(lawyer_id: UUID, decision: Decision, request: Request, response: Response) -> ReviewState:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        row = connection.execute(
            "UPDATE lawyer_profiles SET verification_status=%s,verification_note=%s,reviewed_by=%s,reviewed_at=now(),"
            "updated_at=now() WHERE user_id=%s AND verification_status='pending' RETURNING user_id",
            (decision.status, decision.note, session.user.id, lawyer_id),
        ).fetchone()
        if not row:
            current = review_record(connection, lawyer_id)
            if current and current["status"] == decision.status and current["note"] == decision.note:
                return ReviewState(**current)
            raise HTTPException(409, "This submission is no longer pending.")
        record_transition(connection, lawyer_id, session.user.id, "verification_" + decision.status)
        return ReviewState(status=decision.status, note=decision.note)
