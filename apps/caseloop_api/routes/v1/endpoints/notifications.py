from fastapi import APIRouter, Request, Response

from ....auth.permissions import member_transaction

router = APIRouter(tags=["case activity"])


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
        # Asked advocates are not case members yet, so new leads cannot reach them
        # through the matter's activity feed.
        requests = connection.execute(
            "SELECT request_id AS id,ref_id,title,expires_at FROM app.requested_matters "
            "WHERE status='requested' AND proposal_id IS NULL AND expires_at>now() "
            "AND case_status IN ('open','in_review') ORDER BY expires_at",
        ).fetchall()
        return {"activity":updates,"unread":unread,"reminders":reminders,"requests":requests}
