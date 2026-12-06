import base64
import os
import time
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from redis import Redis, RedisError

from ...auth.permissions import member_case, member_transaction
from ...core.timeline import record_activity

router = APIRouter(prefix="/v1/cases/{reference}", tags=["workspace"])
realtime = Redis.from_url(os.getenv("REDIS_URL","redis://127.0.0.1:6379/0"), socket_connect_timeout=1)


class MessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


@router.get("/messages")
def messages(reference: str, request: Request, response: Response) -> list[dict]:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference)
        rows = connection.execute("SELECT id,sender_id=%s AS mine,envelope,created_at FROM messages "
                                  "WHERE case_id=%s ORDER BY created_at,id", (user_id, case_id)).fetchall()
        for row in rows:
            envelope = row.pop("envelope")
            row["body"] = base64.b64decode(envelope["payload"]).decode() if envelope["algorithm"] == "plain" else None
        return rows


@router.post("/messages")
def send_message(reference: str, message: MessageInput, request: Request, response: Response,
                 idempotency_key: Annotated[UUID, Header()]) -> dict:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        message_id = uuid5(user_id, f"message/{case_id}/{idempotency_key}")
        envelope = {"version": 1, "algorithm": "plain", "payload": base64.b64encode(message.body.encode()).decode()}
        prior = connection.execute("SELECT envelope FROM messages WHERE id=%s", (message_id,)).fetchone()
        if prior and prior["envelope"] != envelope:
            raise HTTPException(409, "This submission key was already used.")
        if not prior:
            connection.execute("INSERT INTO messages(id,case_id,sender_id,envelope) VALUES(%s,%s,%s,%s)",
                               (message_id, case_id, user_id, Jsonb(envelope)))
            record_activity(connection, case_id, user_id, "message_sent", "New case message")
    # PostgreSQL is authoritative. A lost wakeup is repaired by the stream's
    # periodic revision check, including a crash between commit and publish.
    try:
        realtime.publish("case-messages:" + reference, "updated")
    except RedisError:
        pass
    return {"id": message_id}


class ReadMessages(BaseModel):
    ids: list[UUID] = Field(max_length=500)


@router.put("/messages/read")
def mark_read(reference: str, receipts: ReadMessages, request: Request, response: Response) -> dict:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference)
        connection.execute("INSERT INTO message_reads(message_id,reader_id) SELECT id,%s FROM messages "
                           "WHERE case_id=%s AND id=ANY(%s) AND sender_id<>%s ON CONFLICT DO NOTHING",
                           (user_id, case_id, receipts.ids, user_id))
        return {"ok": True}


@router.get("/messages/stream")
def stream(reference: str, request: Request, response: Response):
    def latest():
        with member_transaction(request, response) as (connection, _):
            case_id = member_case(connection, reference)
            return connection.execute("SELECT count(*) AS revision FROM messages WHERE case_id=%s",
                                      (case_id,)).fetchone()["revision"]
    revision = latest()

    def changes():
        previous = revision
        yield f"data: {previous}\n\n"
        with realtime.pubsub(ignore_subscribe_messages=True) as subscriber:
            try:
                subscriber.subscribe("case-messages:" + reference)
            except RedisError:
                pass
            for _ in range(6):
                try:
                    subscriber.get_message(timeout=5)
                except (RedisError, RuntimeError):
                    time.sleep(5)
                try:
                    current = latest()
                except HTTPException:
                    return
                if previous != current:
                    yield f"data: {current}\n\n"
                    previous = current
                else:
                    yield ": keepalive\n\n"
    return StreamingResponse(changes(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
