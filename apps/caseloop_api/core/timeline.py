def record_activity(connection, case_id, user_id, category, title):
    connection.execute("INSERT INTO timeline_events(case_id,actor_user_id,category,title) VALUES(%s,%s,%s,%s)",
                       (case_id, user_id, category, title))
    connection.execute("UPDATE cases SET last_activity_at=now() WHERE id=%s", (case_id,))
