import { sql } from 'drizzle-orm';
import { withService } from '../db/client.js';

export async function prepareHearingReminders(caseId?: string) {
  return withService(async tx => {
    await tx.execute(sql`
      INSERT INTO hearing_reminders(entry_id,recipient_id)
      SELECT e.id,m.user_id FROM calendar_entries e
      JOIN case_members m ON m.case_id=e.case_id JOIN users u ON u.id=m.user_id
      WHERE e.kind='hearing' AND u.is_active AND u.email_verified
        AND (${caseId ?? null}::uuid IS NULL OR e.case_id=${caseId ?? null}::uuid)
        AND (e.due_at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1
      ON CONFLICT DO NOTHING
    `);
    const pending = await tx.execute<{id:string}>(sql`
      SELECT r.id FROM hearing_reminders r JOIN calendar_entries e ON e.id=r.entry_id
      WHERE r.email_sent_at IS NULL AND e.due_at>now()
        AND (${caseId ?? null}::uuid IS NULL OR e.case_id=${caseId ?? null}::uuid)
      ORDER BY r.created_at,r.id
    `);
    return pending.rows.map(row=>row.id);
  });
}

export async function deliverHearingReminder(id:string, origin:string, send:(to:string,subject:string,text:string)=>Promise<void>) {
  await withService(async tx => {
    const pending = await tx.execute<{email:string;ref_id:string}>(sql`
      SELECT u.email,c.ref_id FROM hearing_reminders r JOIN calendar_entries e ON e.id=r.entry_id
      JOIN cases c ON c.id=e.case_id JOIN users u ON u.id=r.recipient_id
      JOIN case_members m ON m.case_id=c.id AND m.user_id=u.id
      WHERE r.id=${id} AND r.email_sent_at IS NULL AND u.is_active AND u.email_verified
        AND e.due_at>now() FOR UPDATE OF r
    `);
    const recipient = pending.rows[0];
    if (!recipient) return;
    const link = new URL('/cases/' + encodeURIComponent(recipient.ref_id),origin);
    await send(recipient.email,'Hearing reminder for '+recipient.ref_id,
      'A hearing is scheduled for your case. Check the case calendar for details.\n\n'+link);
    await tx.execute(sql`UPDATE hearing_reminders SET email_sent_at=now() WHERE id=${id}`);
  });
}
