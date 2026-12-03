import os
from functools import lru_cache
from typing import Annotated
from uuid import UUID, uuid5

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .database import with_rls
from .matters import require_member_account, require_session

router = APIRouter(prefix="/v1/cases/{reference}/files", tags=["case files"])
MAX_FILE_BYTES = 10 * 1024 * 1024
CASE_QUOTA_BYTES = 100 * 1024 * 1024
SIGNED_URL_SECONDS = 300


@lru_cache
def storage_client():
    return boto3.client("s3", region_name="ap-south-1", endpoint_url=os.getenv("CASELOOP_STORAGE_ENDPOINT"),
                        config=Config(signature_version="s3v4", retries={"max_attempts": 2}))


def storage_bucket():
    bucket = os.getenv("CASELOOP_STORAGE_BUCKET")
    if not bucket:
        raise HTTPException(503, "Document storage is unavailable.")
    return bucket


class FileInput(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f/\\]+$")
    size: int = Field(gt=0, le=MAX_FILE_BYTES)
    category: str = Field(default="Case file", min_length=1, max_length=80)


class CaseFile(FileInput):
    id: UUID


class UploadTicket(BaseModel):
    id: UUID
    url: str


def member_case(connection, reference, *, lock=False):
    query = "SELECT id FROM cases WHERE ref_id = %s"
    case = connection.execute(query + (" FOR UPDATE" if lock else ""), (reference,)).fetchone()
    if not case:
        raise HTTPException(404, "Matter unavailable.")
    return case["id"]


@router.get("")
def list_files(reference: str, request: Request, response: Response) -> list[CaseFile]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        case_id = member_case(connection, reference)
        return connection.execute("SELECT id,name,size,category FROM documents WHERE case_id=%s AND uploaded "
                                  "ORDER BY created_at DESC,id", (case_id,)).fetchall()


@router.post("")
def begin_upload(reference: str, file: FileInput, request: Request, response: Response,
                 idempotency_key: Annotated[UUID, Header()]) -> UploadTicket:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        case_id = member_case(connection, reference, lock=True)
        file_id = uuid5(session.user.id, f"upload/{case_id}/{idempotency_key}")
        key = f"cases/{case_id}/{file_id}"
        prior = connection.execute("SELECT name,size,category FROM documents WHERE id=%s", (file_id,)).fetchone()
        if prior and prior != file.model_dump():
            raise HTTPException(409, "Upload details have changed.")
        if not prior:
            used = connection.execute("SELECT coalesce(sum(size),0) AS used FROM documents WHERE case_id=%s",
                                      (case_id,)).fetchone()["used"]
            if used + file.size > CASE_QUOTA_BYTES:
                raise HTTPException(413, "The 100 MiB case quota has been reached.")
            connection.execute("INSERT INTO documents (id,case_id,name,size,category,storage_key,uploaded_by,uploaded) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s,false)",
                               (file_id, case_id, file.name, file.size, file.category, key, session.user.id))
        bucket = storage_bucket()
        url = storage_client().generate_presigned_url("put_object", Params={
            "Bucket": bucket, "Key": key, "ContentLength": file.size, "IfNoneMatch": "*",
        }, ExpiresIn=SIGNED_URL_SECONDS)
        return UploadTicket(id=file_id, url=url)


@router.put("/{file_id}/complete")
def complete_upload(reference: str, file_id: UUID, request: Request, response: Response) -> CaseFile:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        case_id = member_case(connection, reference)
        file = connection.execute("SELECT * FROM documents WHERE id=%s AND case_id=%s AND uploaded_by=%s FOR UPDATE",
                                  (file_id, case_id, session.user.id)).fetchone()
        if not file:
            raise HTTPException(404, "File unavailable.")
        if not file["uploaded"]:
            bucket = storage_bucket()
            try:
                stored = storage_client().head_object(Bucket=bucket, Key=file["storage_key"])
            except ClientError as error:
                if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                    raise HTTPException(409, "The upload has not arrived.") from error
                raise HTTPException(503, "Document storage is unavailable.") from error
            except BotoCoreError as error:
                raise HTTPException(503, "Document storage is unavailable.") from error
            if stored["ContentLength"] != file["size"]:
                raise HTTPException(409, "The uploaded file has a different size.")
            connection.execute("UPDATE documents SET uploaded=true WHERE id=%s", (file_id,))
        return CaseFile(**file)


@router.get("/{file_id}/download")
def download(reference: str, file_id: UUID, request: Request, response: Response) -> dict[str, str]:
    session = require_session(request, response)
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_member_account(connection, session)
        case_id = member_case(connection, reference)
        file = connection.execute("SELECT storage_key,name FROM documents WHERE id=%s AND case_id=%s AND uploaded",
                                  (file_id, case_id)).fetchone()
        if not file:
            raise HTTPException(404, "File unavailable.")
        bucket = storage_bucket()
        from urllib.parse import quote
        url = storage_client().generate_presigned_url("get_object", Params={
            "Bucket": bucket, "Key": file["storage_key"], "ResponseContentType": "application/octet-stream",
            "ResponseContentDisposition": "attachment; filename*=UTF-8''" + quote(file["name"], safe=""),
        }, ExpiresIn=SIGNED_URL_SECONDS)
        connection.execute("INSERT INTO audit_logs (entity_id,entity_type,actor_user_id,action) "
                           "VALUES (%s,'document',%s,'download_authorized')", (str(file_id), session.user.id))
        return {"url": url}
