from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .database import with_rls
from .files import member_case
from .matching import member_transaction
from .matters import MatterInput, require_session
from .people import require_admin
from .workspace import activity

router = APIRouter(prefix="/v1", tags=["case activity"])


@router.get("/notifications")
def notifications(request: Request, response: Response) -> dict:
    with member_transaction(request, response) as (connection, user_id):
        updates = connection.execute(
            "SELECT c.ref_id,t.title,t.created_at FROM timeline_events t JOIN cases c ON c.id=t.case_id "
            "WHERE t.actor_user_id IS DISTINCT FROM %s ORDER BY t.created_at DESC,t.id LIMIT 50", (user_id,),
        ).fetchall()
        unread = connection.execute(
            "SELECT c.ref_id,count(*) AS unread FROM messages m JOIN cases c ON c.id=m.case_id "
            "WHERE m.sender_id<>%s AND NOT EXISTS(SELECT 1 FROM message_reads r "
            "WHERE r.message_id=m.id AND r.reader_id=%s) GROUP BY c.ref_id", (user_id,user_id),
        ).fetchall()
        reminders = connection.execute(
            "SELECT c.ref_id,e.due_at FROM hearing_reminders r JOIN calendar_entries e ON e.id=r.entry_id "
            "JOIN cases c ON c.id=e.case_id WHERE e.due_at>now() ORDER BY e.due_at",
        ).fetchall()
        return {"activity":updates,"unread":unread,"reminders":reminders}


@router.get("/admin/funnel")
def funnel(request: Request, response: Response) -> dict[str,int]:
    session = require_session(request, response)
    stages = ("job_posted", "proposal_sent", "proposal_accepted", "case_completed")
    with with_rls(request.app.state.database, session.user.id) as connection:
        require_admin(connection, session)
        rows = connection.execute("SELECT name,count(DISTINCT case_id) AS cases FROM events "
                                  "WHERE name=ANY(%s) GROUP BY name", (list(stages),)).fetchall()
        return {**dict.fromkeys(stages, 0), **{row["name"]:row["cases"] for row in rows}}


def membership(connection, case_id, user_id):
    return connection.execute("SELECT member_role FROM case_members WHERE case_id=%s AND user_id=%s",
                              (case_id,user_id)).fetchone()["member_role"]


class StatusChange(BaseModel):
    status: Literal["open", "active", "on_hold", "closed", "cancelled"]


@router.put("/cases/{reference}/status")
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
        activity(connection,case_id,user_id,action,"Matter "+change.status.replace("_"," "))
        connection.execute("INSERT INTO audit_logs(entity_id,entity_type,action,actor_user_id) VALUES(%s,'case',%s,%s)",
                           (str(case_id),action,user_id))
        connection.execute("INSERT INTO events(case_id,name,user_id) VALUES(%s,%s,%s)",(case_id,action,user_id))
        return change


@router.put("/cases/{reference}")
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
