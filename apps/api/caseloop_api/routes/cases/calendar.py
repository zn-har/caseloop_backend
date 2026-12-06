from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, Field

from ...auth.permissions import member_case, member_transaction
from ...core.timeline import record_activity

router = APIRouter(prefix="/v1/cases/{reference}", tags=["workspace"])


class EntryInput(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    kind: Literal["hearing", "deadline", "task"]
    dueAt: AwareDatetime
    assignedTo: UUID | None = None


@router.get("/calendar")
def calendar(reference: str, request: Request, response: Response) -> dict:
    with member_transaction(request, response) as (connection, _):
        case_id = member_case(connection, reference)
        members = connection.execute("SELECT user_id AS id,member_role AS role FROM case_members WHERE case_id=%s "
                                     "ORDER BY member_role,user_id", (case_id,)).fetchall()
        entries = connection.execute("SELECT id,title,kind,due_at,assigned_to,completed FROM calendar_entries "
                                     "WHERE case_id=%s ORDER BY due_at,id", (case_id,)).fetchall()
        return {"members": members, "entries": entries}


@router.post("/calendar")
def add_entry(reference: str, entry: EntryInput, request: Request, response: Response,
              idempotency_key: Annotated[UUID, Header()]) -> dict:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        entry_id = uuid5(user_id, f"calendar/{case_id}/{idempotency_key}")
        if entry.assignedTo and not connection.execute("SELECT 1 FROM case_members WHERE case_id=%s AND user_id=%s",
                                                       (case_id, entry.assignedTo)).fetchone():
            raise HTTPException(422, "Choose a case member.")
        prior = connection.execute("SELECT title,kind,due_at,assigned_to FROM calendar_entries WHERE id=%s",
                                   (entry_id,)).fetchone()
        if prior and tuple(prior.values()) != (entry.title, entry.kind, entry.dueAt, entry.assignedTo):
            raise HTTPException(409, "This submission key was already used.")
        if not prior:
            connection.execute("INSERT INTO calendar_entries(id,case_id,kind,title,due_at,assigned_to,created_by) "
                               "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                               (entry_id, case_id, entry.kind, entry.title, entry.dueAt, entry.assignedTo, user_id))
            record_activity(connection, case_id, user_id, "calendar_added", entry.kind.capitalize() + " scheduled")
        return {"id": entry_id}


@router.put("/calendar/{entry_id}/complete")
def complete_task(reference: str, entry_id: UUID, request: Request, response: Response) -> dict:
    with member_transaction(request, response) as (connection, user_id):
        case_id = member_case(connection, reference, lock=True)
        task = connection.execute("SELECT completed FROM calendar_entries WHERE case_id=%s AND id=%s AND kind='task'",
                                  (case_id, entry_id)).fetchone()
        if not task:
            raise HTTPException(404, "Task unavailable.")
        if not task["completed"]:
            connection.execute("UPDATE calendar_entries SET completed=true WHERE id=%s", (entry_id,))
            record_activity(connection, case_id, user_id, "task_completed", "Task completed")
        return {"completed": True}
